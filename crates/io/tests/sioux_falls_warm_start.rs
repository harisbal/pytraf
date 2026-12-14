//! Warm starts reach the same equilibrium as cold ones after the network or demand changed.

use std::collections::HashMap;

use pytraf_core::{
    Bpr, ClassSpec, Edge, GradientProjectionOptions, MultiClassResult, Network, NoDelay, OdDemand,
    REMOVED_LINK, SolverError, TurnException, TurnOptions, TurnRule, TurnTable, WarmStart,
    gradient_projection_multiclass, gradient_projection_multiclass_from,
};
use pytraf_io::tntp::{Demand, TntpNetwork, read_net, read_trips};

fn data() -> (TntpNetwork, Demand) {
    let dir = concat!(env!("CARGO_MANIFEST_DIR"), "/../../data/tntp/SiouxFalls");
    (
        read_net(format!("{dir}/SiouxFalls_net.tntp")).unwrap(),
        read_trips(format!("{dir}/SiouxFalls_trips.tntp")).unwrap(),
    )
}

struct Case {
    network: Network,
    turns: TurnTable,
    vdf: Bpr,
    /// Old link id -> new one.
    map: Vec<u32>,
    /// Old node id -> new one.
    nodes: Vec<u32>,
}

/// The network without `closed`. The remaining links, and if asked the nodes, are numbered
/// backwards, so nothing keeps its id.
fn changed(net: &TntpNetwork, closed: &[u32], renumber_nodes: bool, bans: &[(u32, u32)]) -> Case {
    let nn = net.network.num_nodes() as u32;
    let nodes: Vec<u32> = (0..nn)
        .map(|n| if renumber_nodes { nn - 1 - n } else { n })
        .collect();
    let kept: Vec<u32> = (0..net.network.num_links() as u32)
        .rev()
        .filter(|l| !closed.contains(l))
        .collect();
    let mut map = vec![REMOVED_LINK; net.network.num_links()];
    let mut edges = Vec::new();
    for (new, &old) in kept.iter().enumerate() {
        map[old as usize] = new as u32;
        edges.push(Edge {
            link_id: new as u32,
            from: nodes[net.network.from_node(old) as usize],
            to: nodes[net.network.to_node(old) as usize],
        });
    }
    let network = Network::from_edges(nn as usize, &edges).unwrap();
    let bans: Vec<TurnException> = bans
        .iter()
        .map(|&(a, b)| TurnException {
            from_link: map[a as usize],
            to_link: map[b as usize],
            rule: TurnRule::Ban,
        })
        .collect();
    let endpoints = vec![false; nn as usize];
    let turns = TurnTable::build(&network, &endpoints, &bans, TurnOptions::default()).unwrap();
    let pick = |v: &[f64]| kept.iter().map(|&l| v[l as usize]).collect::<Vec<f64>>();
    let vdf = Bpr::new(
        pick(&net.free_flow_time),
        pick(&net.capacity),
        pick(&net.b),
        pick(&net.power),
    )
    .unwrap();
    Case {
        network,
        turns,
        vdf,
        map,
        nodes,
    }
}

fn demand(trips: &Demand, nodes: &[u32], flow: impl Fn(usize, f64) -> f64) -> OdDemand {
    let renumber = |v: &[u32]| v.iter().map(|&n| nodes[n as usize]).collect::<Vec<u32>>();
    let flows: Vec<f64> = trips
        .flows
        .iter()
        .enumerate()
        .map(|(i, &q)| flow(i, q))
        .collect();
    OdDemand::from_triples(
        nodes.len(),
        &renumber(&trips.origins),
        &renumber(&trips.destinations),
        &flows,
    )
    .unwrap()
}

fn solve(
    case: &Case,
    classes: &[ClassSpec],
    warm: Option<&WarmStart>,
    max_iterations: usize,
) -> MultiClassResult {
    let options = GradientProjectionOptions {
        max_iterations,
        gap_tolerance: 1e-10,
        ..Default::default()
    };
    let (n, t, v) = (&case.network, &case.turns, &case.vdf);
    let delay = NoDelay::new(t.num_turns());
    match warm {
        None => gradient_projection_multiclass(n, t, v, &delay, classes, options),
        Some(w) => gradient_projection_multiclass_from(n, t, v, &delay, classes, options, w),
    }
    .unwrap()
}

/// Every path is drivable on `case` and the path flows add up to the demand.
fn check_paths(result: &MultiClassResult, case: &Case, classes: &[ClassSpec]) {
    for (class, spec) in result.classes.iter().zip(classes) {
        let mut routed: HashMap<(u32, u32), f64> = HashMap::new();
        for (origin, dest, links, turns, flow) in class.paths.iter_with_turns() {
            assert_eq!(case.network.from_node(links[0]), origin);
            assert_eq!(case.network.to_node(*links.last().unwrap()), dest);
            let expected = case.turns.path_turns(&links).expect("allowed turns");
            assert!(expected.iter().zip(&turns).all(|(&a, &b)| a as u32 == b));
            if let Some(allowed) = spec.allowed_links {
                assert!(links.iter().all(|&l| allowed[l as usize]));
            }
            *routed.entry((origin, dest)).or_default() += flow;
        }
        for origin in 0..case.network.num_nodes() as u32 {
            let (dests, flows) = spec.demand.from_origin(origin);
            for (&d, &q) in dests.iter().zip(flows) {
                let got = routed.remove(&(origin, d)).unwrap_or(0.0);
                assert!(
                    (got - q).abs() < 1e-8 * q.max(1.0),
                    "{origin}->{d}: {got} vs {q}"
                );
            }
        }
        assert!(routed.is_empty(), "flow without demand");
    }
}

fn assert_same_volumes(a: &MultiClassResult, b: &MultiClassResult) {
    assert!(a.converged && b.converged);
    for (x, y) in a.link_volume.iter().zip(&b.link_volume) {
        assert!((x - y).abs() < 0.5, "{x} vs {y}");
    }
}

/// Solves `before`, then `after` cold and warm, and returns (before, cold, warm).
fn compare(
    before: (&Case, &OdDemand),
    after: (&Case, &OdDemand),
) -> (MultiClassResult, MultiClassResult, MultiClassResult) {
    let base = solve(before.0, &[ClassSpec::new(before.1)], None, 2000);
    let classes = [ClassSpec::new(after.1)];
    let warm = WarmStart {
        paths: &[Some(&base.classes[0].paths)],
        link_map: Some(&after.0.map),
    };
    // The starting point itself must already be a valid assignment.
    check_paths(&solve(after.0, &classes, Some(&warm), 0), after.0, &classes);
    let cold = solve(after.0, &classes, None, 2000);
    let warm = solve(after.0, &classes, Some(&warm), 2000);
    check_paths(&warm, after.0, &classes);
    assert_same_volumes(&cold, &warm);
    (base, cold, warm)
}

/// The unchanged network with its original ids.
fn original(net: &TntpNetwork) -> Case {
    let mut case = changed(net, &[], false, &[]);
    let nl = net.network.num_links() as u32;
    let edges: Vec<Edge> = (0..nl)
        .map(|l| Edge {
            link_id: l,
            from: net.network.from_node(l),
            to: net.network.to_node(l),
        })
        .collect();
    case.network = Network::from_edges(net.network.num_nodes(), &edges).unwrap();
    case.turns =
        TurnTable::build(&case.network, &net.is_endpoint, &[], TurnOptions::default()).unwrap();
    case.vdf = Bpr::new(
        net.free_flow_time.clone(),
        net.capacity.clone(),
        net.b.clone(),
        net.power.clone(),
    )
    .unwrap();
    case.map = (0..nl).collect();
    case
}

#[test]
fn an_unchanged_problem_is_solved_after_one_sweep() {
    let (net, trips) = data();
    let case = original(&net);
    let demand = demand(&trips, &case.nodes, |_, q| q);
    let classes = [ClassSpec::new(&demand)];
    let base = solve(&case, &classes, None, 2000);
    let warm = WarmStart {
        paths: &[Some(&base.classes[0].paths)],
        link_map: None,
    };
    let again = solve(&case, &classes, Some(&warm), 2000);
    assert!(
        again.converged && again.iterations <= 2,
        "{}",
        again.iterations
    );
    let summary = again.warm_start.unwrap();
    assert_eq!(summary.kept_paths, base.classes[0].paths.num_paths());
    assert_eq!(summary.reassigned_flow, 0.0);
    assert_same_volumes(&base, &again);
    assert!(base.warm_start.is_none());
}

#[test]
fn closed_links_with_every_id_renumbered() {
    let (net, trips) = data();
    let before = original(&net);
    for renumber_nodes in [false, true] {
        let after = changed(&net, &[15, 26, 48], renumber_nodes, &[]);
        let (base, _, warm) = compare(
            (&before, &demand(&trips, &before.nodes, |_, q| q)),
            (&after, &demand(&trips, &after.nodes, |_, q| q)),
        );
        // Exactly the flow of the closed paths is reassigned.
        let closed: f64 = base.classes[0]
            .paths
            .iter()
            .filter(|(_, _, links, _)| links.iter().any(|l| [15, 26, 48].contains(l)))
            .map(|(_, _, _, flow)| flow)
            .sum();
        let summary = warm.warm_start.unwrap();
        assert!(closed > 0.0 && (summary.reassigned_flow - closed).abs() < 1e-6 * closed);
    }
}

#[test]
fn a_reopened_link_and_a_banned_turn() {
    let (net, trips) = data();
    let all = original(&net);
    let closed = changed(&net, &[15], false, &[]);
    let q = demand(&trips, &all.nodes, |_, q| q);
    // Reopening: the map goes from the reduced network back to the full one.
    let base = solve(&closed, &[ClassSpec::new(&q)], None, 2000);
    let mut back = vec![0; closed.network.num_links()];
    for (old, &new) in closed.map.iter().enumerate() {
        if new != REMOVED_LINK {
            back[new as usize] = old as u32;
        }
    }
    let warm = WarmStart {
        paths: &[Some(&base.classes[0].paths)],
        link_map: Some(&back),
    };
    let classes = [ClassSpec::new(&q)];
    let reopened = solve(&all, &classes, Some(&warm), 2000);
    check_paths(&reopened, &all, &classes);
    assert_same_volumes(&solve(&all, &classes, None, 2000), &reopened);
    assert_eq!(reopened.warm_start.unwrap().reassigned_flow, 0.0);

    // Ban the turn that carries the most flow.
    let full = solve(&all, &classes, None, 2000);
    let busiest = (0..all.turns.num_turns())
        .max_by(|&a, &b| full.turn_volume[a].total_cmp(&full.turn_volume[b]))
        .unwrap();
    let ban = (all.turns.from_link(busiest), all.turns.to_link(busiest));
    let banned = changed(&net, &[], false, &[ban]);
    let (_, _, warm) = compare((&all, &q), (&banned, &q));
    let moved = warm.warm_start.unwrap().reassigned_flow;
    assert!((moved - full.turn_volume[busiest]).abs() < 1e-6 * moved);
}

#[test]
fn changed_demand_with_new_and_vanished_pairs() {
    let (net, trips) = data();
    let case = original(&net);
    let before = demand(&trips, &case.nodes, |i, q| if i % 5 == 0 { 0.0 } else { q });
    let after = demand(&trips, &case.nodes, |i, q| match i % 7 {
        0 => 0.0,
        1 => 1.8 * q,
        _ => q,
    });
    let (_, _, warm) = compare((&case, &before), (&case, &after));
    assert!(warm.warm_start.unwrap().reassigned_flow > 0.0);
}

#[test]
fn several_classes_one_restricted_and_one_new() {
    let (net, trips) = data();
    let case = original(&net);
    let cars = demand(&trips, &case.nodes, |_, q| 0.8 * q);
    let trucks = demand(&trips, &case.nodes, |_, q| 0.1 * q);
    let base = solve(
        &case,
        &[
            ClassSpec::new(&cars),
            ClassSpec {
                pce: 2.0,
                ..ClassSpec::new(&trucks)
            },
        ],
        None,
        2000,
    );
    let mut allowed = vec![true; case.network.num_links()];
    allowed[15] = false;
    allowed[26] = false;
    let classes = [
        ClassSpec {
            pce: 2.0,
            allowed_links: Some(&allowed),
            ..ClassSpec::new(&trucks)
        },
        ClassSpec::new(&cars),
        ClassSpec::new(&trucks),
    ];
    let warm = WarmStart {
        paths: &[
            Some(&base.classes[1].paths),
            Some(&base.classes[0].paths),
            None,
        ],
        link_map: None,
    };
    let cold = solve(&case, &classes, None, 2000);
    let warm = solve(&case, &classes, Some(&warm), 2000);
    check_paths(&warm, &case, &classes);
    assert_same_volumes(&cold, &warm);
    // The whole third class and the trucks on the closed links.
    assert!(warm.warm_start.unwrap().reassigned_flow > trucks.total());
}

#[test]
fn a_wrong_link_map_is_slower_but_not_wrong() {
    let (net, trips) = data();
    let case = original(&net);
    let q = demand(&trips, &case.nodes, |_, q| q);
    let classes = [ClassSpec::new(&q)];
    let base = solve(&case, &classes, None, 2000);
    let shifted: Vec<u32> = (0..case.network.num_links() as u32)
        .map(|l| (l + 1) % case.network.num_links() as u32)
        .collect();
    let warm = WarmStart {
        paths: &[Some(&base.classes[0].paths)],
        link_map: Some(&shifted),
    };
    let result = solve(&case, &classes, Some(&warm), 2000);
    check_paths(&result, &case, &classes);
    assert_same_volumes(&base, &result);
}

#[test]
fn rejects_a_warm_start_that_does_not_fit() {
    let (net, trips) = data();
    let case = original(&net);
    let q = demand(&trips, &case.nodes, |_, q| q);
    let classes = [ClassSpec::new(&q)];
    let delay = NoDelay::new(case.turns.num_turns());
    let run = |warm: WarmStart| {
        gradient_projection_multiclass_from(
            &case.network,
            &case.turns,
            &case.vdf,
            &delay,
            &classes,
            GradientProjectionOptions::default(),
            &warm,
        )
        .map(|_| ())
    };
    let no_class = WarmStart {
        paths: &[],
        link_map: None,
    };
    assert!(matches!(
        run(no_class),
        Err(SolverError::InvalidWarmStart { .. })
    ));
    let bad_link = WarmStart {
        paths: &[None],
        link_map: Some(&[10_000]),
    };
    assert!(matches!(
        run(bad_link),
        Err(SolverError::InvalidWarmStart { .. })
    ));
}
