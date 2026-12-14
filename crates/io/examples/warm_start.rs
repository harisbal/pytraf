//! Compares starting from scratch with starting from an earlier equilibrium after a change.
//!
//!   cargo run --release -p pytraf-io --example warm_start -- ChicagoSketch 1e-5
//!
//! Arguments: network folder under `data/tntp` (default ChicagoSketch) and gap tolerance
//! (default 1e-5). The earlier equilibrium is solved to the same gap.

use std::time::Instant;

use pytraf_core::{
    Bpr, ClassSpec, Edge, GradientProjectionOptions, MultiClassResult, Network, NoDelay, OdDemand,
    REMOVED_LINK, TurnOptions, TurnTable, Vdf, WarmStart, find_unrouted,
    gradient_projection_multiclass, gradient_projection_multiclass_from,
};
use pytraf_io::tntp::{Demand, TntpNetwork, read_net, read_trips};

/// The network without the links for which `closed` is true, and the map from old to new ids.
fn without_links(
    net: &TntpNetwork,
    closed: &[bool],
    capacity_factor: &[f64],
) -> (Network, TurnTable, Bpr, Vec<u32>) {
    let mut map = vec![REMOVED_LINK; closed.len()];
    let mut edges = Vec::new();
    let mut kept = Vec::new();
    for old in 0..closed.len() {
        if !closed[old] {
            map[old] = edges.len() as u32;
            edges.push(Edge {
                link_id: edges.len() as u32,
                from: net.network.from_node(old as u32),
                to: net.network.to_node(old as u32),
            });
            kept.push(old);
        }
    }
    let network = Network::from_edges(net.network.num_nodes(), &edges).expect("network");
    let turns =
        TurnTable::build(&network, &net.is_endpoint, &[], TurnOptions::default()).expect("turns");
    let pick = |v: &[f64]| kept.iter().map(|&l| v[l]).collect::<Vec<f64>>();
    let capacity = kept
        .iter()
        .map(|&l| net.capacity[l] * capacity_factor[l])
        .collect();
    let vdf = Bpr::new(
        pick(&net.free_flow_time),
        capacity,
        pick(&net.b),
        pick(&net.power),
    )
    .expect("BPR parameters");
    (network, turns, vdf, map)
}

fn demand(net: &TntpNetwork, trips: &Demand, factor: f64) -> OdDemand {
    let flows: Vec<f64> = trips.flows.iter().map(|q| q * factor).collect();
    OdDemand::from_triples(
        net.network.num_nodes(),
        &trips.origins,
        &trips.destinations,
        &flows,
    )
    .expect("demand")
}

fn main() {
    let mut args = std::env::args().skip(1);
    let name = args.next().unwrap_or_else(|| "ChicagoSketch".into());
    let gap: f64 = args.next().map_or(1e-5, |a| a.parse().expect("gap"));
    let dir = format!("{}/../../data/tntp/{name}", env!("CARGO_MANIFEST_DIR"));
    let net = read_net(format!("{dir}/{name}_net.tntp")).expect("net file");
    let trips = read_trips(format!("{dir}/{name}_trips.tntp")).expect("trips file");
    let nl = net.network.num_links();
    let options = GradientProjectionOptions {
        max_iterations: 1000,
        gap_tolerance: gap,
        ..Default::default()
    };

    let run = |closed: &[bool],
               capacity: &[f64],
               factor: f64,
               base: Option<&MultiClassResult>|
     -> (MultiClassResult, f64, f64, f64) {
        let (network, turns, vdf, map) = without_links(&net, closed, capacity);
        let all = demand(&net, &trips, factor);
        let unrouted =
            find_unrouted(&network, &turns, &[ClassSpec::new(&all)]).expect("valid classes");
        let dropped: std::collections::HashSet<(u32, u32)> =
            unrouted.iter().map(|u| (u.origin, u.destination)).collect();
        let demand = all.retain(|o, d| !dropped.contains(&(o, d)));
        let classes = [ClassSpec::new(&demand)];
        let delay = NoDelay::new(turns.num_turns());
        let t = Instant::now();
        let result = match base {
            None => {
                gradient_projection_multiclass(&network, &turns, &vdf, &delay, &classes, options)
            }
            Some(base) => gradient_projection_multiclass_from(
                &network,
                &turns,
                &vdf,
                &delay,
                &classes,
                options,
                &WarmStart {
                    paths: &[Some(&base.classes[0].paths)],
                    link_map: Some(&map),
                },
            ),
        }
        .expect("solve");
        let unrouted = 0.0 + unrouted.iter().map(|u| u.flow).sum::<f64>();
        let seconds = t.elapsed().as_secs_f64();
        let objective = vdf.integral(&result.link_volume);
        (result, seconds, unrouted, objective)
    };

    let open = vec![false; nl];
    let full = vec![1.0; nl];
    let (base, seconds, _, _) = run(&open, &full, 1.0, None);
    println!(
        "{name}, gap {gap:.0e}: base {} sweeps, {seconds:.2}s",
        base.iterations
    );

    // Only links between ordinary nodes: closing a zone's connector just strands the zone.
    let mut by_flow: Vec<usize> = (0..nl)
        .filter(|&l| {
            !net.is_endpoint[net.network.from_node(l as u32) as usize]
                && !net.is_endpoint[net.network.to_node(l as u32) as usize]
        })
        .collect();
    by_flow.sort_by(|&a, &b| base.link_volume[b].total_cmp(&base.link_volume[a]));
    let close = |links: &[usize]| {
        let mut closed = open.clone();
        links.iter().for_each(|&l| closed[l] = true);
        closed
    };
    let spread: Vec<usize> = by_flow
        .iter()
        .copied()
        .step_by((by_flow.len() / 20).max(1))
        .collect();
    let mut reduced = full.clone();
    by_flow.iter().take(20).for_each(|&l| reduced[l] = 0.5);

    let cases = [
        ("nothing changed", open.clone(), full.clone(), 1.0),
        ("demand +5%", open.clone(), full.clone(), 1.05),
        ("demand +30%", open.clone(), full.clone(), 1.3),
        (
            "20 busiest links at half capacity",
            open.clone(),
            reduced,
            1.0,
        ),
        (
            "median link closed",
            close(&[by_flow[by_flow.len() / 2]]),
            full.clone(),
            1.0,
        ),
        (
            "busiest link closed",
            close(&by_flow[..1]),
            full.clone(),
            1.0,
        ),
        (
            "5 busiest links closed",
            close(&by_flow[..5]),
            full.clone(),
            1.0,
        ),
        (
            "20 links closed across the network",
            close(&spread),
            full.clone(),
            1.0,
        ),
    ];
    println!(
        "{:<36} {:>12} {:>14} {:>8} {:>10} {:>10} {:>9} {:>9} {:>10}",
        "change",
        "cold sweeps",
        "warm sweeps",
        "cold s",
        "warm s",
        "reassigned",
        "unrouted",
        "flow diff",
        "objective"
    );
    for (label, closed, capacity, factor) in cases {
        let (cold, cold_s, unrouted, cold_objective) = run(&closed, &capacity, factor, None);
        let (warm, warm_s, _, warm_objective) = run(&closed, &capacity, factor, Some(&base));
        let total = trips.flows.iter().sum::<f64>() * factor;
        let diff = cold
            .link_volume
            .iter()
            .zip(&warm.link_volume)
            .map(|(a, b)| (a - b).abs())
            .fold(0.0, f64::max);
        println!(
            "{label:<36} {:>12} {:>14} {cold_s:>8.2} {warm_s:>10.2} {:>9.1}% {:>8.1}% {diff:>9.2} {:>10.0e}",
            cold.iterations,
            warm.iterations,
            100.0 * warm.warm_start.expect("warm start").reassigned_flow / total,
            100.0 * unrouted / total,
            (warm_objective / cold_objective - 1.0).abs(),
        );
        assert!(cold.converged && warm.converged, "{label} did not converge");
    }
}
