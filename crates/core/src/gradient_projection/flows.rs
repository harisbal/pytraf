//! Flows per class, the total cost, the exact gap, and the first load of stranded demand.

use super::*;

/// Vehicle flows of one class on links and turns.
pub(super) struct ClassFlows {
    pub(super) link: Vec<f64>,
    pub(super) turn: Vec<f64>,
}

/// Rebuilds every class's vehicle flows and the PCE-weighted volumes from path flows, which
/// removes accumulated rounding drift.
pub(super) fn recompute_flows(
    stores: &[PathStore],
    classes: &[ClassSpec],
    class_flows: &mut [ClassFlows],
    links: &mut [f64],
    turns: &mut [f64],
) {
    links.fill(0.0);
    turns.fill(0.0);
    for ((store, class), flows) in stores.iter().zip(classes).zip(class_flows.iter_mut()) {
        flows.link.fill(0.0);
        flows.turn.fill(0.0);
        store.add_flows(&mut flows.link, &mut flows.turn);
        for (volume, &flow) in links.iter_mut().zip(&flows.link) {
            *volume += class.pce * flow;
        }
        for (volume, &flow) in turns.iter_mut().zip(&flows.turn) {
            *volume += class.pce * flow;
        }
    }
}

/// Total cost of all vehicles at the current costs: what the relative gap is measured against.
pub(super) fn total_cost<V: Vdf, T: Vdf>(state: &State<V, T>, class_flows: &[ClassFlows]) -> f64 {
    let mut total = 0.0;
    for (k, flows) in class_flows.iter().enumerate() {
        for (&flow, &cost) in flows.link.iter().zip(&state.class_link_cost[k]) {
            if flow > 0.0 {
                total += flow * cost;
            }
        }
        for (&flow, &cost) in flows.turn.iter().zip(&state.turns.cost) {
            total += flow * cost;
        }
    }
    total
}

/// Relative gap from fresh shortest paths for every OD pair of every class, all at the
/// current costs: `1 - (cost of shortest paths) / (cost of current flows)`.
pub(super) fn exact_gap<V: Vdf, T: Vdf>(
    network: &Network,
    table: &TurnTable,
    state: &State<V, T>,
    stores: &[PathStore],
) -> f64 {
    // One pair of partial sums per origin, added up in order, so the result does not depend
    // on how the work was split across threads.
    let class_costs = &state.class_link_cost;
    let turn_cost = &state.turns.cost;
    let per_origin: Vec<(f64, f64)> = (0..network.num_nodes())
        .into_par_iter()
        .map_init(
            || TurnSearch::new(network),
            |search, origin| {
                let (mut current, mut shortest) = (0.0, 0.0);
                let mut step_cost = Vec::new();
                for (k, store) in stores.iter().enumerate() {
                    let block = &store.origins[origin];
                    if block.ods.is_empty() {
                        continue;
                    }
                    block.step_costs_into(&class_costs[k], turn_cost, &mut step_cost);
                    for od in &block.ods {
                        for path in &od.paths {
                            current += path.flow * step_cost[path.leaf as usize];
                        }
                    }
                    search.run(network, table, &class_costs[k], turn_cost, origin as u32);
                    for od in &block.ods {
                        shortest += od.demand * search.node_dist(od.dest);
                    }
                }
                (current, shortest)
            },
        )
        .collect();
    let current: f64 = per_origin.iter().map(|&(c, _)| c).sum();
    let shortest: f64 = per_origin.iter().map(|&(_, s)| s).sum();
    if current <= 0.0 {
        return 0.0;
    }
    ((current - shortest) / current).max(0.0)
}

/// Completes the starting paths of one origin (one block per class) by putting every OD
/// pair's stranded demand on its cheapest path at the given costs.
pub(super) fn assign_stranded(
    network: &Network,
    table: &TurnTable,
    class_costs: &[Vec<f64>],
    turn_cost: &[f64],
    origin: u32,
    blocks: &mut [StartBlock],
    search: &mut TurnSearch,
) -> Result<(), SolverError> {
    let (mut path, mut path_turns) = (Vec::new(), Vec::new());
    for (k, start) in blocks.iter_mut().enumerate() {
        let block = &mut start.paths;
        let mut searched = false;
        for (od, &stranded) in start.stranded.iter().enumerate() {
            if stranded <= 0.0 {
                continue;
            }
            if !searched {
                search.run(network, table, &class_costs[k], turn_cost, origin);
                searched = true;
            }
            let dest = block.ods[od].dest;
            if !search.path_into(dest, &mut path) {
                return Err(SolverError::ClassUnreachable {
                    class: k,
                    origin,
                    destination: dest,
                });
            }
            let p = block.find_path(od, &path).unwrap_or_else(|| {
                assert!(
                    table.path_turns_into(&path, &mut path_turns),
                    "search paths follow table turns"
                );
                block.add_path(od, &path, &path_turns)
            });
            block.ods[od].paths[p].flow += stranded;
        }
    }
    Ok(())
}
