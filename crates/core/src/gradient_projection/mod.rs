//! Path-based user-equilibrium assignment by gradient projection.
//!
//! Every OD pair of every traffic class keeps a small set of paths. A sweep visits the
//! origins one at a time (Gauss-Seidel). For each origin and each class it finds every
//! destination's current cheapest path, adds it to the set if new, and shifts flow from
//! the other paths to the cheapest one with a Newton step. After every single shift, the
//! cost and derivative of the links and turns whose flow changed are refreshed, so the
//! next shift sees the new costs.
//!
//! A path costs the sum of its link costs and turn costs. A link costs its travel time,
//! which depends on the total PCE-weighted volume of all classes, plus the class's own
//! extra cost on that link. A turn costs its fixed penalty from the turn table plus a delay
//! that depends on the turn's own volume (`turn_vdf`), so each turn behaves like a
//! pseudo-link. Interacting junction models (delay depending on other flows) are not
//! supported.
//!
//! With several classes of different PCE the equilibrium problem has no single objective
//! (it is asymmetric), so convergence is judged by the relative gap only.

use std::time::Instant;

use crate::order::{OriginOrder, OriginSequencer};
use crate::path_store::{OriginPaths, PathStore, Stretch};
use crate::warm_start::{self, StartBlock, WarmStart, WarmStartSummary};
use rayon::prelude::*;

mod discover;
mod flows;
mod state;
#[cfg(test)]
mod tests;

use discover::*;
use flows::*;
use state::*;

use crate::{AssignmentError, Network, NoDelay, OdDemand, SolverError, TurnSearch, TurnTable, Vdf};

#[derive(Debug, Clone, Copy)]
pub struct GradientProjectionOptions {
    /// Maximum number of sweeps over all origins.
    pub max_iterations: usize,
    /// Stop when the relative gap is at or below this.
    pub gap_tolerance: f64,
    pub origin_order: OriginOrder,
    /// How many origins have their shortest paths searched in parallel before their flow
    /// shifts are applied, one origin at a time. The searches of a chunk use the costs from
    /// the start of the chunk, which can only make a newly found path slightly stale: it is
    /// still a valid path, and the shifts themselves always use current costs. Larger chunks
    /// use more cores but need a few more sweeps, and the effect depends on how big the chunk
    /// is compared with the number of origins. `1` is the plain sequential sweep and `0`
    /// (the default) chooses automatically: about 1/32 of the origins, between 1 and 64.
    /// Results do not depend on the number of threads.
    pub chunk_size: usize,
}

impl Default for GradientProjectionOptions {
    fn default() -> Self {
        GradientProjectionOptions {
            max_iterations: 200,
            gap_tolerance: 1e-6,
            origin_order: OriginOrder::Fixed,
            chunk_size: 0,
        }
    }
}

/// Where the solver spent its time, in seconds.
#[derive(Debug, Clone, Copy, Default, PartialEq)]
pub struct PhaseTimes {
    /// Shortest-path searches during sweeps, including finding which paths are new
    /// (the parallel part of a sweep).
    pub shortest_paths: f64,
    /// Adding shortest paths to the path sets and shifting flow between paths.
    pub flow_updates: f64,
    /// Rebuilding volumes from path flows and refreshing every cost, once per sweep.
    pub sweep_rebuild: f64,
    /// Exact gap checks (one shortest-path search per origin, plus a pass over all paths).
    pub gap_checks: f64,
    /// Building the starting solution.
    pub initial_assignment: f64,
}

/// One traffic class: its own demand and its own view of the network.
#[derive(Debug, Clone, Copy)]
pub struct ClassSpec<'a> {
    pub demand: &'a OdDemand,
    /// How many passenger-car units one vehicle of this class loads on the network
    /// (e.g. 1.0 for cars, 2.5 for trucks). Must be positive.
    pub pce: f64,
    /// Extra generalised cost of using each link, in the same units as travel time
    /// (a toll divided by the class's value of time, a per-length charge, ...).
    /// `None` means no extra cost. Must be non-negative.
    pub extra_link_cost: Option<&'a [f64]>,
    /// Which links this class may use. `None` means all. A turn is usable only if both
    /// of its links are.
    pub allowed_links: Option<&'a [bool]>,
}

impl<'a> ClassSpec<'a> {
    /// A plain class: PCE 1, no extra costs, every link allowed.
    pub fn new(demand: &'a OdDemand) -> ClassSpec<'a> {
        ClassSpec {
            demand,
            pce: 1.0,
            extra_link_cost: None,
            allowed_links: None,
        }
    }

    /// Cost of `link` for this class, given the link's travel time.
    fn link_cost(&self, link: usize, time: f64) -> f64 {
        if self.allowed_links.is_some_and(|allowed| !allowed[link]) {
            return f64::INFINITY; // the shortest-path search treats this as "cannot use"
        }
        time + self.extra_link_cost.map_or(0.0, |extra| extra[link])
    }
}

/// What one class ended up with.
#[derive(Debug)]
pub struct ClassResult {
    /// Vehicles of this class on each link.
    pub link_flow: Vec<f64>,
    /// Vehicles of this class on each turn.
    pub turn_flow: Vec<f64>,
    pub paths: PathStore,
}

#[derive(Debug)]
pub struct MultiClassResult {
    pub classes: Vec<ClassResult>,
    /// PCE-weighted volume on each link: what the travel time depends on.
    pub link_volume: Vec<f64>,
    /// PCE-weighted volume on each turn.
    pub turn_volume: Vec<f64>,
    /// Number of sweeps performed.
    pub iterations: usize,
    /// Exact relative gap, from shortest paths at one consistent cost snapshot.
    pub relative_gap: f64,
    pub converged: bool,
    /// Cheap per-sweep gap estimate, measured while sweeping (costs change during a sweep).
    pub sweep_gaps: Vec<f64>,
    pub times: PhaseTimes,
    /// What was reused, when the solve started from an earlier result.
    pub warm_start: Option<WarmStartSummary>,
}

#[derive(Debug)]
pub struct GradientProjectionResult {
    pub link_flow: Vec<f64>,
    pub turn_flow: Vec<f64>,
    pub paths: PathStore,
    /// Number of sweeps performed.
    pub iterations: usize,
    /// Exact relative gap, from shortest paths at one consistent cost snapshot.
    pub relative_gap: f64,
    /// Beckmann objective: link integrals, turn delay integrals and fixed turn penalties.
    pub objective: f64,
    pub converged: bool,
    /// Cheap per-sweep gap estimate, measured while sweeping (costs change during a sweep).
    pub sweep_gaps: Vec<f64>,
    pub times: PhaseTimes,
}

fn validate_classes(network: &Network, classes: &[ClassSpec]) -> Result<(), SolverError> {
    let (nl, nn) = (network.num_links(), network.num_nodes());
    let bad = |class, reason| Err(SolverError::InvalidClass { class, reason });
    for (k, c) in classes.iter().enumerate() {
        if !(c.pce.is_finite() && c.pce > 0.0) {
            return bad(k, "pce must be positive and finite");
        }
        if c.demand.num_nodes() != nn {
            return bad(k, "demand was built for a different number of nodes");
        }
        if let Some(extra) = c.extra_link_cost {
            if extra.len() != nl {
                return bad(k, "extra_link_cost needs one entry per link");
            }
            if extra.iter().any(|x| !x.is_finite() || *x < 0.0) {
                return bad(k, "extra_link_cost must be finite and non-negative");
            }
        }
        if c.allowed_links.is_some_and(|a| a.len() != nl) {
            return bad(k, "allowed_links needs one entry per link");
        }
    }
    Ok(())
}

/// Demand between two nodes that its class has no allowed path between.
#[derive(Debug, Clone, PartialEq)]
pub struct Unrouted {
    /// Index of the class.
    pub class: usize,
    pub origin: u32,
    pub destination: u32,
    pub flow: f64,
}

/// Lists the demand of every class that cannot be routed, ordered by origin, then class.
///
/// Whether a path exists does not depend on link costs, so one search per origin and class
/// answers it for the whole solve. Passing `classes` with this demand removed to
/// [`gradient_projection_multiclass`] cannot fail with
/// [`SolverError::ClassUnreachable`]. Trips with `origin == destination` and zero flows
/// are never listed.
pub fn find_unrouted(
    network: &Network,
    turns: &TurnTable,
    classes: &[ClassSpec],
) -> Result<Vec<Unrouted>, SolverError> {
    validate_classes(network, classes)?;
    let class_costs: Vec<Vec<f64>> = classes
        .iter()
        .map(|c| {
            (0..network.num_links())
                .map(|l| c.link_cost(l, 1.0))
                .collect()
        })
        .collect();
    let turn_cost = vec![0.0; turns.num_turns()];
    let per_origin: Vec<Vec<Unrouted>> = (0..network.num_nodes() as u32)
        .into_par_iter()
        .map_init(
            || (TurnSearch::new(network), Vec::new()),
            |(search, path), origin| {
                let mut found = Vec::new();
                for (k, class) in classes.iter().enumerate() {
                    let (destinations, quantities) = class.demand.from_origin(origin);
                    let mut searched = false;
                    for (&destination, &flow) in destinations.iter().zip(quantities) {
                        if destination == origin || flow == 0.0 {
                            continue;
                        }
                        if !searched {
                            search.run(network, turns, &class_costs[k], &turn_cost, origin);
                            searched = true;
                        }
                        if !search.path_into(destination, path) {
                            found.push(Unrouted {
                                class: k,
                                origin,
                                destination,
                                flow,
                            });
                        }
                    }
                }
                found.sort_by_key(|u| u.class);
                found
            },
        )
        .collect();
    Ok(per_origin.into_iter().flatten().collect())
}

/// Gradient projection with link delays and fixed turn penalties only, one class.
pub fn gradient_projection<V: Vdf>(
    network: &Network,
    turns: &TurnTable,
    vdf: &V,
    demand: &OdDemand,
    options: GradientProjectionOptions,
) -> Result<GradientProjectionResult, SolverError> {
    let no_delay = NoDelay::new(turns.num_turns());
    gradient_projection_with_turn_delays(network, turns, vdf, &no_delay, demand, options)
}

/// The Beckmann objective at the given link and turn volumes: the link and turn delay
/// integrals plus the fixed turn penalties. It is the objective of the equilibrium only for
/// one class with PCE 1, where volumes are vehicle flows.
pub fn beckmann_objective<V: Vdf, T: Vdf>(
    turns: &TurnTable,
    vdf: &V,
    turn_vdf: &T,
    link_volume: &[f64],
    turn_volume: &[f64],
) -> f64 {
    let penalties: f64 = (0..turns.num_turns())
        .map(|t| turns.penalty(t) * turn_volume[t])
        .sum();
    vdf.integral(link_volume) + turn_vdf.integral(turn_volume) + penalties
}

/// Gradient projection, one class, where turns also have a flow-dependent delay
/// `turn_vdf`, indexed by turn id.
pub fn gradient_projection_with_turn_delays<V: Vdf, T: Vdf>(
    network: &Network,
    turns: &TurnTable,
    vdf: &V,
    turn_vdf: &T,
    demand: &OdDemand,
    options: GradientProjectionOptions,
) -> Result<GradientProjectionResult, SolverError> {
    let classes = [ClassSpec::new(demand)];
    let mut multi = gradient_projection_multiclass(
        network, turns, vdf, turn_vdf, &classes, options,
    )
    .map_err(|e| match e {
        SolverError::ClassUnreachable {
            origin,
            destination,
            ..
        } => SolverError::Assignment(AssignmentError::Unreachable {
            origin,
            destination,
        }),
        other => other,
    })?;
    // One class with PCE 1: volumes are the vehicle flows, so the Beckmann objective applies.
    let objective =
        beckmann_objective(turns, vdf, turn_vdf, &multi.link_volume, &multi.turn_volume);
    let class = multi.classes.pop().expect("one class");
    Ok(GradientProjectionResult {
        link_flow: class.link_flow,
        turn_flow: class.turn_flow,
        paths: class.paths,
        iterations: multi.iterations,
        relative_gap: multi.relative_gap,
        objective,
        converged: multi.converged,
        sweep_gaps: multi.sweep_gaps,
        times: multi.times,
    })
}

/// Gradient projection for several traffic classes sharing the network.
///
/// Link and turn delays depend on the PCE-weighted total volume. Each class has its own
/// demand, extra link costs and allowed links, and chooses its own paths.
pub fn gradient_projection_multiclass<V: Vdf, T: Vdf>(
    network: &Network,
    turns: &TurnTable,
    vdf: &V,
    turn_vdf: &T,
    classes: &[ClassSpec],
    options: GradientProjectionOptions,
) -> Result<MultiClassResult, SolverError> {
    solve(network, turns, vdf, turn_vdf, classes, options, None)
}

/// Like [`gradient_projection_multiclass`], but starts from the paths of an earlier result.
///
/// The network, demand, costs and allowed links may all have changed since. Earlier paths that
/// can no longer be driven are dropped and their flow starts on the cheapest path at the costs
/// the other flows cause. The equilibrium and its accuracy do not depend on the start; after a small change
/// it only takes fewer sweeps to get there.
pub fn gradient_projection_multiclass_from<V: Vdf, T: Vdf>(
    network: &Network,
    turns: &TurnTable,
    vdf: &V,
    turn_vdf: &T,
    classes: &[ClassSpec],
    options: GradientProjectionOptions,
    warm_start: &WarmStart,
) -> Result<MultiClassResult, SolverError> {
    warm_start::validate(warm_start, classes.len(), network.num_links())?;
    solve(
        network,
        turns,
        vdf,
        turn_vdf,
        classes,
        options,
        Some(warm_start),
    )
}

fn solve<V: Vdf, T: Vdf>(
    network: &Network,
    turns: &TurnTable,
    vdf: &V,
    turn_vdf: &T,
    classes: &[ClassSpec],
    options: GradientProjectionOptions,
    warm: Option<&WarmStart>,
) -> Result<MultiClassResult, SolverError> {
    let (nl, nt, nn) = (network.num_links(), turns.num_turns(), network.num_nodes());
    if vdf.len() != nl {
        return Err(SolverError::WrongNumberOfLinks {
            expected: nl,
            found: vdf.len(),
        });
    }
    if turn_vdf.len() != nt {
        return Err(SolverError::WrongNumberOfTurns {
            expected: nt,
            found: turn_vdf.len(),
        });
    }
    validate_classes(network, classes)?;

    let mut state = State {
        links: Elements::new(nl),
        turns: Elements::new(nt),
        class_link_cost: vec![vec![0.0; nl]; classes.len()],
        classes,
        vdf,
        turn_vdf,
        table: turns,
    };
    state.refresh_all();

    let started = Instant::now();
    let mut times = PhaseTimes::default();

    let mut stores: Vec<PathStore> = classes.iter().map(|_| PathStore::new(nn)).collect();
    let mut class_flows: Vec<ClassFlows> = classes
        .iter()
        .map(|_| ClassFlows {
            link: vec![0.0; nl],
            turn: vec![0.0; nt],
        })
        .collect();

    // The starting paths: what an earlier result offers, if there is one.
    let mut blocks: Vec<Vec<StartBlock>> = (0..nn).map(|_| Vec::new()).collect();
    for (k, class) in classes.iter().enumerate() {
        let earlier = warm.and_then(|w| w.paths[k]);
        let link_map = warm.and_then(|w| w.link_map);
        let started = warm_start::start_blocks(network, turns, class, earlier, link_map);
        for (origin, block) in blocks.iter_mut().zip(started) {
            origin.push(block);
        }
    }
    let summary = warm.map(|_| WarmStartSummary {
        kept_paths: blocks
            .iter()
            .flatten()
            .flat_map(|b| &b.paths.ods)
            .map(|od| od.paths.len())
            .sum(),
        // An empty sum of floats is -0.0.
        reassigned_flow: 0.0
            + blocks
                .iter()
                .flatten()
                .flat_map(|b| &b.stranded)
                .sum::<f64>(),
    });
    if summary.is_some_and(|s| s.kept_paths > 0) {
        // Price the network with the flows that are already on it.
        let mut scratch = Vec::new();
        for (k, class) in classes.iter().enumerate() {
            let flows = &mut class_flows[k];
            for origin in &blocks {
                origin[k]
                    .paths
                    .add_flows(&mut scratch, &mut flows.link, &mut flows.turn);
            }
            for (volume, &flow) in state.links.flow.iter_mut().zip(&flows.link) {
                *volume += class.pce * flow;
            }
            for (volume, &flow) in state.turns.flow.iter_mut().zip(&flows.turn) {
                *volume += class.pce * flow;
            }
        }
        state.refresh_all();
    }
    // Everything else goes on the cheapest path: all demand at zero-flow costs without a
    // warm start, only the stranded part with one.
    blocks
        .par_iter_mut()
        .enumerate()
        .map_init(
            || TurnSearch::new(network),
            |search, (origin, blocks)| {
                assign_stranded(
                    network,
                    turns,
                    &state.class_link_cost,
                    &state.turns.cost,
                    origin as u32,
                    blocks,
                    search,
                )
            },
        )
        .collect::<Vec<_>>()
        .into_iter()
        .collect::<Result<(), SolverError>>()?;
    let mut origin_total = vec![0.0; nn];
    for (origin, blocks) in blocks.into_iter().enumerate() {
        for (k, block) in blocks.into_iter().enumerate() {
            origin_total[origin] += block.paths.ods.iter().map(|od| od.demand).sum::<f64>();
            stores[k].origins[origin] = block.paths;
        }
    }
    recompute_flows(
        &stores,
        classes,
        &mut class_flows,
        &mut state.links.flow,
        &mut state.turns.flow,
    );
    state.refresh_all();
    times.initial_assignment = started.elapsed().as_secs_f64();

    let origin_demand: Vec<(u32, f64)> = (0..nn as u32)
        .filter(|&o| origin_total[o as usize] > 0.0)
        .map(|o| (o, origin_total[o as usize]))
        .collect();
    let has_demand = !origin_demand.is_empty();
    let num_origins = origin_demand.len();
    let mut sequencer = OriginSequencer::new(options.origin_order, nn, origin_demand);
    let mut work = Work {
        path_cost: Vec::new(),
        mine: Stretch::default(),
        other: Stretch::default(),
        compared: (u32::MAX, u32::MAX),
        links: KindWork::new(nl),
        turns: KindWork::new(nt),
    };
    let mut sweep_gaps = Vec::new();
    let mut iterations = 0;
    let chunk_size = match options.chunk_size {
        0 => (num_origins / 32).clamp(1, 64),
        n => n,
    };
    let mut main_searcher = Searcher::new(network);
    // How much the cheap per-sweep estimate has understated the exact gap so far. An exact
    // check costs about a sweep's worth of shortest-path searches, so it is only run once the
    // estimate, scaled by this, could pass.
    let mut understatement = 1.0_f64;

    let finish = |state: State<V, T>,
                  stores: Vec<PathStore>,
                  class_flows: Vec<ClassFlows>,
                  iterations,
                  gap: f64,
                  sweep_gaps,
                  times| {
        MultiClassResult {
            classes: stores
                .into_iter()
                .zip(class_flows)
                .map(|(paths, flows)| ClassResult {
                    link_flow: flows.link,
                    turn_flow: flows.turn,
                    paths,
                })
                .collect(),
            link_volume: state.links.flow,
            turn_volume: state.turns.flow,
            iterations,
            relative_gap: gap,
            converged: gap <= options.gap_tolerance,
            sweep_gaps,
            times,
            warm_start: summary,
        }
    };

    if !has_demand {
        return Ok(finish(
            state,
            stores,
            class_flows,
            0,
            0.0,
            sweep_gaps,
            times,
        ));
    }

    loop {
        if iterations >= options.max_iterations {
            let checked = Instant::now();
            let gap = exact_gap(network, turns, &state, &stores);
            times.gap_checks += checked.elapsed().as_secs_f64();
            return Ok(finish(
                state,
                stores,
                class_flows,
                iterations,
                gap,
                sweep_gaps,
                times,
            ));
        }

        let mut excess = 0.0;
        let order = sequencer.next_sweep();
        for chunk in order.chunks(chunk_size) {
            // Searches only read costs and path sets, so a chunk's origins can be searched
            // at the same time. The shifts below use the costs as they are at that moment.
            let searched = Instant::now();
            let found: Vec<Result<Discovery, SolverError>> = if chunk.len() > 1 {
                chunk
                    .par_iter()
                    .map_init(
                        || Searcher::new(network),
                        |searcher, &origin| {
                            discover(
                                network,
                                turns,
                                &state.class_link_cost,
                                &state.turns.cost,
                                &stores,
                                origin,
                                searcher,
                            )
                        },
                    )
                    .collect()
            } else {
                chunk
                    .iter()
                    .map(|&origin| {
                        discover(
                            network,
                            turns,
                            &state.class_link_cost,
                            &state.turns.cost,
                            &stores,
                            origin,
                            &mut main_searcher,
                        )
                    })
                    .collect()
            };
            times.shortest_paths += searched.elapsed().as_secs_f64();

            for (&origin, found) in chunk.iter().zip(found) {
                let found = found?;
                let updating = Instant::now();
                let mut origin_excess = 0.0;
                for entry in &found.entries {
                    let k = entry.class as usize;
                    let od = entry.od as usize;
                    let block = &mut stores[k].origins[origin as usize];
                    let reference = if entry.existing == NEW_PATH {
                        let links = &found.links
                            [entry.link_start as usize..(entry.link_start + entry.len) as usize];
                        let turn_ids = &found.turns[entry.turn_start as usize
                            ..(entry.turn_start + entry.len.saturating_sub(1)) as usize];
                        block.add_path(od, links, turn_ids)
                    } else {
                        entry.existing as usize
                    };
                    origin_excess += equilibrate_od(block, od, k, reference, &mut state, &mut work);
                }
                for store in stores.iter_mut() {
                    store.origins[origin as usize].compact_if_needed();
                }
                excess += origin_excess;
                sequencer.record_gap(origin, origin_excess);
                times.flow_updates += updating.elapsed().as_secs_f64();
            }
        }
        iterations += 1;
        let rebuilding = Instant::now();
        recompute_flows(
            &stores,
            classes,
            &mut class_flows,
            &mut state.links.flow,
            &mut state.turns.flow,
        );
        state.refresh_all();
        let total = total_cost(&state, &class_flows);
        times.sweep_rebuild += rebuilding.elapsed().as_secs_f64();
        sweep_gaps.push(if total > 0.0 { excess / total } else { 0.0 });

        let estimate = *sweep_gaps.last().unwrap();
        if estimate * understatement <= options.gap_tolerance {
            // The sweep estimate mixes cost snapshots; confirm with a consistent one.
            let checked = Instant::now();
            let gap = exact_gap(network, turns, &state, &stores);
            times.gap_checks += checked.elapsed().as_secs_f64();
            if estimate > 0.0 {
                understatement = understatement.max(gap / estimate);
            }
            if gap <= options.gap_tolerance {
                return Ok(finish(
                    state,
                    stores,
                    class_flows,
                    iterations,
                    gap,
                    sweep_gaps,
                    times,
                ));
            }
        }
    }
}
