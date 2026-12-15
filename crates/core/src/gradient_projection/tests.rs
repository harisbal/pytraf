use super::*;
use crate::{
    Bpr, Edge, FrankWolfeOptions, TurnException, TurnOptions, TurnRule, frank_wolfe,
    frank_wolfe_with_turn_delays,
};
use std::collections::HashMap;

fn bpr(t0: &[f64], cap: &[f64], power: f64) -> Bpr {
    let n = t0.len();
    Bpr::new(t0.to_vec(), cap.to_vec(), vec![1.0; n], vec![power; n]).unwrap()
}

fn setup(
    num_nodes: usize,
    edges: &[(u32, u32)],
    od: &[(u32, u32, f64)],
) -> (Network, TurnTable, OdDemand) {
    let edges: Vec<Edge> = edges
        .iter()
        .enumerate()
        .map(|(i, &(from, to))| Edge {
            link_id: i as u32,
            from,
            to,
        })
        .collect();
    let net = Network::from_edges(num_nodes, &edges).unwrap();
    let turns =
        TurnTable::build(&net, &vec![false; num_nodes], &[], TurnOptions::default()).unwrap();
    let (o, d, q): (Vec<u32>, Vec<u32>, Vec<f64>) = (
        od.iter().map(|x| x.0).collect(),
        od.iter().map(|x| x.1).collect(),
        od.iter().map(|x| x.2).collect(),
    );
    let demand = OdDemand::from_triples(num_nodes, &o, &d, &q).unwrap();
    (net, turns, demand)
}

fn tight(max_iterations: usize) -> GradientProjectionOptions {
    GradientProjectionOptions {
        max_iterations,
        gap_tolerance: 1e-10,
        origin_order: OriginOrder::Fixed,
        ..Default::default()
    }
}

/// Path flows add up to each OD's demand, are positive, follow real turns, and
/// rebuild both the link flows and the turn flows.
fn check_consistency(
    result: &GradientProjectionResult,
    net: &Network,
    turns: &TurnTable,
    demand: &OdDemand,
) {
    let mut per_od: HashMap<(u32, u32), f64> = HashMap::new();
    let mut link_flow = vec![0.0; net.num_links()];
    let mut turn_flow = vec![0.0; turns.num_turns()];
    let mut seen = std::collections::HashSet::new();
    for (origin, dest, links, turn_ids, flow) in result.paths.iter_with_turns() {
        assert!(flow > 0.0, "empty path kept");
        *per_od.entry((origin, dest)).or_default() += flow;
        assert!(
            seen.insert((origin, dest, links.to_vec())),
            "duplicate path"
        );
        assert_eq!(net.from_node(links[0]), origin);
        assert_eq!(net.to_node(*links.last().unwrap()), dest);
        assert_eq!(turn_ids.len(), links.len() - 1);
        for (i, &t) in turn_ids.iter().enumerate() {
            assert_eq!(turns.from_link(t as usize), links[i]);
            assert_eq!(turns.to_link(t as usize), links[i + 1]);
            turn_flow[t as usize] += flow;
        }
        for &a in &links {
            link_flow[a as usize] += flow;
        }
    }
    for origin in 0..net.num_nodes() as u32 {
        let (dests, qs) = demand.from_origin(origin);
        let mut wanted: HashMap<u32, f64> = HashMap::new();
        for (&d, &q) in dests.iter().zip(qs) {
            if d != origin && q > 0.0 {
                *wanted.entry(d).or_default() += q;
            }
        }
        for (d, q) in wanted {
            let got = per_od.get(&(origin, d)).copied().unwrap_or(0.0);
            assert!(
                (got - q).abs() < 1e-8 * q.max(1.0),
                "OD {origin}->{d}: {got} vs {q}"
            );
        }
    }
    for (a, b) in link_flow.iter().zip(&result.link_flow) {
        assert!((a - b).abs() < 1e-8 * b.abs().max(1.0), "link {a} vs {b}");
    }
    for (a, b) in turn_flow.iter().zip(&result.turn_flow) {
        assert!((a - b).abs() < 1e-8 * b.abs().max(1.0), "turn {a} vs {b}");
    }
}

#[test]
fn linear_costs_have_a_closed_form_solution() {
    // c1 = 10 + v1, c2 = 20 + v2, demand 30: equal at v1 = 20, v2 = 10.
    let (net, turns, demand) = setup(2, &[(0, 1), (0, 1)], &[(0, 1, 30.0)]);
    let vdf = bpr(&[10.0, 20.0], &[10.0, 20.0], 1.0);
    let r = gradient_projection(&net, &turns, &vdf, &demand, tight(50)).unwrap();
    assert!(r.converged);
    assert!((r.link_flow[0] - 20.0).abs() < 1e-6, "{:?}", r.link_flow);
    assert!((r.link_flow[1] - 10.0).abs() < 1e-6);
    check_consistency(&r, &net, &turns, &demand);
}

#[test]
fn shared_links_are_left_alone_and_result_matches_frank_wolfe() {
    // Two routes 0-1-3 and 0-2-3 that share the tail 3->4, and a second OD pair on the
    // same links: path overlaps and several ODs per origin are exercised.
    let edges = [(0, 1), (0, 2), (1, 3), (2, 3), (3, 4)];
    let od = [(0, 4, 40.0), (0, 3, 15.0)];
    let (net, turns, demand) = setup(5, &edges, &od);
    let vdf = bpr(
        &[8.0, 12.0, 9.0, 7.0, 5.0],
        &[20.0, 30.0, 25.0, 15.0, 40.0],
        4.0,
    );

    let gp = gradient_projection(&net, &turns, &vdf, &demand, tight(500)).unwrap();
    assert!(gp.converged);
    check_consistency(&gp, &net, &turns, &demand);

    let fw_opts = FrankWolfeOptions {
        max_iterations: 20_000,
        gap_tolerance: 1e-9,
    };
    let fw = frank_wolfe(&net, &turns, &vdf, &demand, fw_opts).unwrap();
    for (a, b) in gp.link_flow.iter().zip(&fw.link_flow) {
        assert!(
            (a - b).abs() < 1e-3,
            "{:?} vs {:?}",
            gp.link_flow,
            fw.link_flow
        );
    }
    // The tail carries all of OD 0->4, whatever the split before it.
    assert!(gp.link_flow[4] >= 40.0 - 1e-9);
}

#[test]
fn a_banned_turn_forces_the_longer_route_and_no_demand_converges_at_once() {
    // 0: A->J, 1: A->X, 2: X->J, 3: J->K, with A->J->K banned.
    let (net, _, demand) = setup(4, &[(0, 2), (0, 1), (1, 2), (2, 3)], &[(0, 3, 10.0)]);
    let ban = TurnException {
        from_link: 0,
        to_link: 3,
        rule: TurnRule::Ban,
    };
    let turns = TurnTable::build(&net, &[false; 4], &[ban], TurnOptions::default()).unwrap();
    let vdf = bpr(&[5.0, 3.0, 3.0, 1.0], &[10.0; 4], 4.0);
    let r = gradient_projection(&net, &turns, &vdf, &demand, tight(10)).unwrap();
    assert!(r.converged);
    assert_eq!(r.paths.num_paths(), 1);
    assert!((r.link_flow[0]).abs() < 1e-12);
    assert!((r.link_flow[3] - 10.0).abs() < 1e-9);

    let nothing = OdDemand::from_triples(4, &[], &[], &[]).unwrap();
    let r = gradient_projection(&net, &turns, &vdf, &nothing, tight(10)).unwrap();
    assert!(r.converged);
    assert_eq!((r.iterations, r.link_flow), (0, vec![0.0; 4]));
}

#[test]
fn rejects_bad_inputs() {
    let (net, turns, demand) = setup(2, &[(0, 1), (0, 1)], &[(0, 1, 1.0)]);
    let small = Bpr::new(vec![1.0], vec![1.0], vec![0.15], vec![4.0]).unwrap();
    assert_eq!(
        gradient_projection(&net, &turns, &small, &demand, tight(1)).unwrap_err(),
        SolverError::WrongNumberOfLinks {
            expected: 2,
            found: 1
        }
    );
    let vdf = bpr(&[1.0, 1.0], &[1.0, 1.0], 4.0);
    assert_eq!(
        gradient_projection_with_turn_delays(
            &net,
            &turns,
            &vdf,
            &NoDelay::new(3),
            &demand,
            tight(1)
        )
        .unwrap_err(),
        SolverError::WrongNumberOfTurns {
            expected: 0,
            found: 3
        }
    );

    // Node 2 cannot be reached from node 0.
    let (net, turns, d) = setup(3, &[(0, 1)], &[(0, 2, 1.0)]);
    let vdf = bpr(&[1.0], &[1.0], 4.0);
    assert_eq!(
        gradient_projection(&net, &turns, &vdf, &d, tight(1)).unwrap_err(),
        SolverError::Assignment(AssignmentError::Unreachable {
            origin: 0,
            destination: 2
        })
    );
}

#[test]
fn zero_iterations_returns_the_all_or_nothing_start() {
    let (net, turns, demand) = setup(2, &[(0, 1), (0, 1)], &[(0, 1, 30.0)]);
    let vdf = bpr(&[10.0, 20.0], &[10.0, 20.0], 1.0);
    let r = gradient_projection(&net, &turns, &vdf, &demand, tight(0)).unwrap();
    assert_eq!(r.iterations, 0);
    assert_eq!(r.link_flow, [30.0, 0.0]);
    assert!(r.relative_gap > 0.0 && !r.converged);
}

// Routes 0->1->3 (links 0, 1) and 0->2->3 (links 2, 3); links cost 3 each.
// Turn (0,1) is turn 0 with delay 2 + 0.2 v; turn (2,3) is turn 1 with a constant delay of 5.
// Equal costs when 6 + 2 + 0.2 vA = 6 + 5, so vA = 15.
fn two_turn_routes(penalty: Option<f64>) -> (Network, TurnTable, Bpr, Bpr, OdDemand) {
    let (net, _, demand) = setup(4, &[(0, 1), (1, 3), (0, 2), (2, 3)], &[(0, 3, 30.0)]);
    let exceptions: Vec<TurnException> = penalty
        .map(|p| TurnException {
            from_link: 2,
            to_link: 3,
            rule: TurnRule::Penalty(p),
        })
        .into_iter()
        .collect();
    let turns = TurnTable::build(&net, &[false; 4], &exceptions, TurnOptions::default()).unwrap();
    let links = Bpr::new(vec![3.0; 4], vec![1.0; 4], vec![0.0; 4], vec![1.0; 4]).unwrap();
    let turn_vdf = Bpr::new(
        vec![2.0, 5.0],
        vec![10.0, 1.0],
        vec![1.0, 0.0],
        vec![1.0, 1.0],
    )
    .unwrap();
    (net, turns, links, turn_vdf, demand)
}

#[test]
fn turn_delays_have_a_closed_form_equilibrium() {
    let (net, turns, links, turn_vdf, demand) = two_turn_routes(None);
    let r =
        gradient_projection_with_turn_delays(&net, &turns, &links, &turn_vdf, &demand, tight(100))
            .unwrap();
    assert!(r.converged);
    assert!((r.turn_flow[0] - 15.0).abs() < 1e-6, "{:?}", r.turn_flow);
    assert!((r.turn_flow[1] - 15.0).abs() < 1e-6);
    check_consistency(&r, &net, &turns, &demand);
}

#[test]
fn fixed_turn_penalties_change_the_equilibrium() {
    // A penalty of 2 on turn (2,3): 8 + 0.2 vA = 13, so vA = 25 and vB = 5.
    let (net, turns, links, turn_vdf, demand) = two_turn_routes(Some(2.0));
    let r =
        gradient_projection_with_turn_delays(&net, &turns, &links, &turn_vdf, &demand, tight(100))
            .unwrap();
    assert!(r.converged);
    assert!((r.turn_flow[0] - 25.0).abs() < 1e-6, "{:?}", r.turn_flow);
    assert!((r.turn_flow[1] - 5.0).abs() < 1e-6);
    // Penalties alone (no delay function) are also honoured: with only penalty 10 on
    // turn (0,1)'s competitor, everyone takes the other route.
    let (net, turns, links, _, demand) = two_turn_routes(Some(10.0));
    let r = gradient_projection(&net, &turns, &links, &demand, tight(100)).unwrap();
    assert!(r.converged);
    // Equal link costs and no other delay: route A (turn cost 0) wins outright.
    assert!((r.turn_flow[0] - 30.0).abs() < 1e-9 && r.turn_flow[1].abs() < 1e-9);
}

#[test]
fn turn_costs_match_frank_wolfe_on_overlapping_paths() {
    // The shared-tail network again, now with a delay on each of its four turns.
    let edges = [(0, 1), (0, 2), (1, 3), (2, 3), (3, 4)];
    let od = [(0, 4, 40.0), (0, 3, 15.0)];
    let (net, turns, demand) = setup(5, &edges, &od);
    assert_eq!(turns.num_turns(), 4);
    let vdf = bpr(
        &[8.0, 12.0, 9.0, 7.0, 5.0],
        &[20.0, 30.0, 25.0, 15.0, 40.0],
        4.0,
    );
    let turn_vdf = Bpr::new(
        vec![1.0, 3.0, 2.0, 4.0],
        vec![15.0, 10.0, 30.0, 20.0],
        vec![2.0, 1.0, 1.5, 1.0],
        vec![2.0, 3.0, 2.0, 1.0],
    )
    .unwrap();

    let gp =
        gradient_projection_with_turn_delays(&net, &turns, &vdf, &turn_vdf, &demand, tight(500))
            .unwrap();
    assert!(gp.converged);
    check_consistency(&gp, &net, &turns, &demand);

    // Frank-Wolfe's slow tail leaves it near a 5e-5 gap after 20 000 iterations on this
    // network, while GP reaches machine precision. So GP is the more accurate side: its
    // objective must not exceed Frank-Wolfe's, and the flows agree to Frank-Wolfe's accuracy.
    let fw_opts = FrankWolfeOptions {
        max_iterations: 20_000,
        gap_tolerance: 1e-6,
    };
    let fw = frank_wolfe_with_turn_delays(&net, &turns, &vdf, &turn_vdf, &demand, fw_opts).unwrap();
    assert!(
        gp.objective <= fw.objective + 1e-9,
        "{} vs {}",
        gp.objective,
        fw.objective
    );
    assert!((fw.objective - gp.objective) / gp.objective < 1e-4);
    for (a, b) in gp.link_flow.iter().zip(&fw.link_flow) {
        assert!(
            (a - b).abs() < 0.05,
            "links {:?} vs {:?}",
            gp.link_flow,
            fw.link_flow
        );
    }
    for (a, b) in gp.turn_flow.iter().zip(&fw.turn_flow) {
        assert!(
            (a - b).abs() < 0.5,
            "turns {:?} vs {:?}",
            gp.turn_flow,
            fw.turn_flow
        );
    }
}

// ---- multi-class ----

fn od(num_nodes: usize, pairs: &[(u32, u32, f64)]) -> OdDemand {
    let o: Vec<u32> = pairs.iter().map(|x| x.0).collect();
    let d: Vec<u32> = pairs.iter().map(|x| x.1).collect();
    let q: Vec<f64> = pairs.iter().map(|x| x.2).collect();
    OdDemand::from_triples(num_nodes, &o, &d, &q).unwrap()
}

fn two_links() -> (Network, TurnTable, Bpr) {
    // c1 = 10 + v1 and c2 = 20 + v2.
    let (net, turns, _) = setup(2, &[(0, 1), (0, 1)], &[(0, 1, 1.0)]);
    (net, turns, bpr(&[10.0, 20.0], &[10.0, 20.0], 1.0))
}

fn multiclass(
    net: &Network,
    turns: &TurnTable,
    vdf: &Bpr,
    classes: &[ClassSpec],
) -> MultiClassResult {
    let no_delay = NoDelay::new(turns.num_turns());
    gradient_projection_multiclass(net, turns, vdf, &no_delay, classes, tight(500)).unwrap()
}

#[test]
fn a_toll_pushes_one_class_off_the_tolled_link() {
    // A: 10 vehicles, no toll. B: 10 vehicles, +5 on link 0.
    // Equilibrium: A all on link 0 (10, 0); B splits (2.5, 7.5); volumes (12.5, 7.5).
    let (net, turns, vdf) = two_links();
    let (a_demand, b_demand) = (od(2, &[(0, 1, 10.0)]), od(2, &[(0, 1, 10.0)]));
    let toll = [5.0, 0.0];
    let a = ClassSpec::new(&a_demand);
    let b = ClassSpec {
        extra_link_cost: Some(&toll),
        ..ClassSpec::new(&b_demand)
    };
    let r = multiclass(&net, &turns, &vdf, &[a, b]);
    assert!(r.converged);
    let (fa, fb) = (&r.classes[0].link_flow, &r.classes[1].link_flow);
    assert!(
        (fa[0] - 10.0).abs() < 1e-6 && fa[1].abs() < 1e-6,
        "A {fa:?}"
    );
    assert!(
        (fb[0] - 2.5).abs() < 1e-6 && (fb[1] - 7.5).abs() < 1e-6,
        "B {fb:?}"
    );
    assert!((r.link_volume[0] - 12.5).abs() < 1e-6 && (r.link_volume[1] - 7.5).abs() < 1e-6);
}

#[test]
fn pce_scales_the_load_a_vehicle_puts_on_the_network() {
    // 15 trucks of PCE 2 load 30 units, the same as 30 cars: volumes (20, 10).
    let (net, turns, vdf) = two_links();
    let demand = od(2, &[(0, 1, 15.0)]);
    let trucks = ClassSpec {
        pce: 2.0,
        ..ClassSpec::new(&demand)
    };
    let r = multiclass(&net, &turns, &vdf, &[trucks]);
    assert!(r.converged);
    assert!((r.link_volume[0] - 20.0).abs() < 1e-6 && (r.link_volume[1] - 10.0).abs() < 1e-6);
    let flow = &r.classes[0].link_flow;
    assert!(
        (flow[0] - 10.0).abs() < 1e-6 && (flow[1] - 5.0).abs() < 1e-6,
        "{flow:?}"
    );
}

#[test]
fn identical_classes_behave_like_one_class_with_their_combined_demand() {
    let (net, turns, vdf) = two_links();
    let (d1, d2) = (od(2, &[(0, 1, 12.0)]), od(2, &[(0, 1, 18.0)]));
    let r = multiclass(
        &net,
        &turns,
        &vdf,
        &[ClassSpec::new(&d1), ClassSpec::new(&d2)],
    );
    assert!(r.converged);
    assert!((r.link_volume[0] - 20.0).abs() < 1e-6 && (r.link_volume[1] - 10.0).abs() < 1e-6);
    for (k, want) in [12.0, 18.0].into_iter().enumerate() {
        let total: f64 = r.classes[k].link_flow.iter().sum();
        assert!((total - want).abs() < 1e-8, "class {k} carries {total}");
    }
}

#[test]
fn find_unrouted_lists_demand_without_an_allowed_path() {
    // Both links run 0 -> 1, so 1 -> 0 has no path; class B may use neither link.
    let (net, turns, vdf) = two_links();
    let a_demand = od(2, &[(0, 1, 5.0), (1, 0, 2.0), (0, 0, 9.0)]);
    let b_demand = od(2, &[(0, 1, 3.0)]);
    let none = [false, false];
    let a = ClassSpec::new(&a_demand);
    let b = ClassSpec {
        allowed_links: Some(&none),
        ..ClassSpec::new(&b_demand)
    };
    let unrouted = find_unrouted(&net, &turns, &[a, b]).unwrap();
    let want = |class, origin, destination, flow| Unrouted {
        class,
        origin,
        destination,
        flow,
    };
    assert_eq!(unrouted, vec![want(1, 0, 1, 3.0), want(0, 1, 0, 2.0)]);

    let a_kept = a_demand.retain(|o, d| (o, d) != (1, 0));
    let b_kept = b_demand.retain(|_, _| false);
    let r = multiclass(
        &net,
        &turns,
        &vdf,
        &[ClassSpec::new(&a_kept), ClassSpec::new(&b_kept)],
    );
    assert!(r.converged);
    assert!((r.link_volume.iter().sum::<f64>() - 5.0).abs() < 1e-8);
}

#[test]
fn a_class_cannot_use_links_it_is_banned_from() {
    // B may only use link 1. A: 25 cars. B: 10 trucks of PCE 1.
    // v2 = 10 + a2: c1 = 10 + a1, c2 = 30 + a2, so a1 = 22.5, a2 = 2.5.
    let (net, turns, vdf) = two_links();
    let (a_demand, b_demand) = (od(2, &[(0, 1, 25.0)]), od(2, &[(0, 1, 10.0)]));
    let allowed = [false, true];
    let a = ClassSpec::new(&a_demand);
    let b = ClassSpec {
        allowed_links: Some(&allowed),
        ..ClassSpec::new(&b_demand)
    };
    let r = multiclass(&net, &turns, &vdf, &[a, b]);
    assert!(r.converged);
    assert_eq!(r.classes[1].link_flow[0], 0.0);
    assert!((r.classes[1].link_flow[1] - 10.0).abs() < 1e-9);
    assert!(
        (r.classes[0].link_flow[0] - 22.5).abs() < 1e-6,
        "{:?}",
        r.classes[0].link_flow
    );
    assert!((r.classes[0].link_flow[1] - 2.5).abs() < 1e-6);
}

#[test]
fn single_class_through_the_multiclass_api_matches_the_wrapper() {
    let edges = [(0, 1), (0, 2), (1, 3), (2, 3), (3, 4)];
    let (net, turns, demand) = setup(5, &edges, &[(0, 4, 40.0), (0, 3, 15.0)]);
    let vdf = bpr(
        &[8.0, 12.0, 9.0, 7.0, 5.0],
        &[20.0, 30.0, 25.0, 15.0, 40.0],
        4.0,
    );
    let single = gradient_projection(&net, &turns, &vdf, &demand, tight(500)).unwrap();
    let multi = multiclass(&net, &turns, &vdf, &[ClassSpec::new(&demand)]);
    assert_eq!(single.link_flow, multi.classes[0].link_flow);
    assert_eq!(single.iterations, multi.iterations);
}

#[test]
fn rejects_bad_classes() {
    let (net, turns, vdf) = two_links();
    let demand = od(2, &[(0, 1, 5.0)]);
    let no_delay = NoDelay::new(0);
    let run = |class: ClassSpec| {
        gradient_projection_multiclass(&net, &turns, &vdf, &no_delay, &[class], tight(5))
            .unwrap_err()
    };
    let invalid = |reason| SolverError::InvalidClass { class: 0, reason };

    let zero_pce = ClassSpec {
        pce: 0.0,
        ..ClassSpec::new(&demand)
    };
    assert_eq!(run(zero_pce), invalid("pce must be positive and finite"));
    let short = [1.0];
    let extra = ClassSpec {
        extra_link_cost: Some(&short),
        ..ClassSpec::new(&demand)
    };
    assert_eq!(
        run(extra),
        invalid("extra_link_cost needs one entry per link")
    );
    let negative = [1.0, -1.0];
    let extra = ClassSpec {
        extra_link_cost: Some(&negative),
        ..ClassSpec::new(&demand)
    };
    assert_eq!(
        run(extra),
        invalid("extra_link_cost must be finite and non-negative")
    );
    let mask = [true];
    let allowed = ClassSpec {
        allowed_links: Some(&mask),
        ..ClassSpec::new(&demand)
    };
    assert_eq!(
        run(allowed),
        invalid("allowed_links needs one entry per link")
    );
    let other_size = od(3, &[(0, 1, 5.0)]);
    assert_eq!(
        run(ClassSpec::new(&other_size)),
        invalid("demand was built for a different number of nodes")
    );

    // Both links banned for a class that has demand.
    let none = [false, false];
    let stuck = ClassSpec {
        allowed_links: Some(&none),
        ..ClassSpec::new(&demand)
    };
    assert_eq!(
        run(stuck),
        SolverError::ClassUnreachable {
            class: 0,
            origin: 0,
            destination: 1
        }
    );
}
