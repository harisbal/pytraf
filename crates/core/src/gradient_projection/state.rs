//! The solver's working state, and the Newton step that moves flow between the paths of one OD pair.

use super::*;

/// Flows of one kind of element (links or turns) with their current costs and cost derivatives.
pub(super) struct Elements {
    pub(super) flow: Vec<f64>,
    pub(super) cost: Vec<f64>,
    pub(super) derivative: Vec<f64>,
}

impl Elements {
    pub(super) fn new(len: usize) -> Elements {
        Elements {
            flow: vec![0.0; len],
            cost: vec![0.0; len],
            derivative: vec![0.0; len],
        }
    }
}

/// Links and turns together, the functions that price them, and each class's link costs.
pub(super) struct State<'a, V: Vdf, T: Vdf> {
    /// `flow` is the PCE-weighted volume and `cost` the travel time.
    pub(super) links: Elements,
    pub(super) turns: Elements,
    /// Per class: travel time plus the class's extra cost; infinite where the class may not go.
    pub(super) class_link_cost: Vec<Vec<f64>>,
    pub(super) classes: &'a [ClassSpec<'a>],
    pub(super) vdf: &'a V,
    pub(super) turn_vdf: &'a T,
    pub(super) table: &'a TurnTable,
}

impl<V: Vdf, T: Vdf> State<'_, V, T> {
    pub(super) fn refresh_link(&mut self, link: usize) {
        // Repeated small shifts can leave a flow a hair below zero.
        let flow = self.links.flow[link].max(0.0);
        let (time, derivative) = self.vdf.cost_and_derivative_at(link, flow);
        self.links.cost[link] = time;
        self.links.derivative[link] = derivative;
        for (k, class) in self.classes.iter().enumerate() {
            self.class_link_cost[k][link] = class.link_cost(link, time);
        }
    }

    pub(super) fn refresh_turn(&mut self, turn: usize) {
        let flow = self.turns.flow[turn].max(0.0);
        let (delay, derivative) = self.turn_vdf.cost_and_derivative_at(turn, flow);
        self.turns.cost[turn] = self.table.penalty(turn) + delay;
        self.turns.derivative[turn] = derivative;
    }

    pub(super) fn refresh_all(&mut self) {
        for link in 0..self.links.flow.len() {
            self.refresh_link(link);
        }
        for turn in 0..self.turns.flow.len() {
            self.refresh_turn(turn);
        }
    }

    /// Cost of a stretch of links and turns for `class`.
    pub(super) fn segment_cost(&self, class: usize, links: &[u32], turns: &[u32]) -> f64 {
        let link_cost: f64 = links
            .iter()
            .map(|&a| self.class_link_cost[class][a as usize])
            .sum();
        let turn_cost: f64 = turns.iter().map(|&t| self.turns.cost[t as usize]).sum();
        link_cost + turn_cost
    }
}

/// A set of ids that can be cleared in O(1) by bumping a stamp.
pub(super) struct Marker {
    pub(super) stamp: Vec<u32>,
    pub(super) current: u32,
}

impl Marker {
    pub(super) fn new(len: usize) -> Marker {
        Marker {
            stamp: vec![0; len],
            current: 0,
        }
    }

    pub(super) fn clear(&mut self) {
        if self.current == u32::MAX {
            self.stamp.fill(0);
            self.current = 0;
        }
        self.current += 1;
    }

    pub(super) fn insert(&mut self, id: u32) {
        self.stamp[id as usize] = self.current;
    }

    pub(super) fn contains(&self, id: u32) -> bool {
        self.stamp[id as usize] == self.current
    }

    /// Replaces the contents with `ids`.
    pub(super) fn reset_to(&mut self, ids: &[u32]) {
        self.clear();
        for &id in ids {
            self.insert(id);
        }
    }
}

/// Elements whose flow changed since the last refresh, each listed once.
pub(super) struct Touched {
    pub(super) seen: Marker,
    pub(super) list: Vec<u32>,
}

impl Touched {
    pub(super) fn new(len: usize) -> Touched {
        Touched {
            seen: Marker::new(len),
            list: Vec::new(),
        }
    }

    pub(super) fn clear(&mut self) {
        self.seen.clear();
        self.list.clear();
    }

    pub(super) fn add(&mut self, id: u32) {
        if !self.seen.contains(id) {
            self.seen.insert(id);
            self.list.push(id);
        }
    }
}

/// Scratch space for one kind of element, reused across OD pairs.
pub(super) struct KindWork {
    pub(super) in_cheapest: Marker,
    pub(super) in_other: Marker,
    pub(super) touched: Touched,
}

impl KindWork {
    pub(super) fn new(len: usize) -> KindWork {
        KindWork {
            in_cheapest: Marker::new(len),
            in_other: Marker::new(len),
            touched: Touched::new(len),
        }
    }
}

pub(super) struct Work {
    pub(super) path_cost: Vec<f64>,
    /// Where the path being looked at and the one it is compared with differ.
    pub(super) mine: Stretch,
    pub(super) other: Stretch,
    /// The two path ends `mine` and `other` currently describe; `u32::MAX` when unset.
    pub(super) compared: (u32, u32),
    pub(super) links: KindWork,
    pub(super) turns: KindWork,
}

/// Sum of `derivative` over the ids that are not in `shared`.
pub(super) fn slope_outside(ids: &[u32], shared: &Marker, derivative: &[f64]) -> f64 {
    ids.iter()
        .filter(|&&a| !shared.contains(a))
        .map(|&a| derivative[a as usize])
        .sum()
}

/// Adds `amount` to the volume of every id not in `shared`, remembering which changed.
pub(super) fn shift(
    ids: &[u32],
    shared: &Marker,
    volume: &mut [f64],
    touched: &mut Touched,
    amount: f64,
) {
    for &a in ids {
        if !shared.contains(a) {
            volume[a as usize] += amount;
            touched.add(a);
        }
    }
}

/// Recomputes cost and derivative of everything whose flow changed, then forgets the list.
pub(super) fn refresh_touched<V: Vdf, T: Vdf>(state: &mut State<V, T>, work: &mut Work) {
    for &a in &work.links.touched.list {
        state.refresh_link(a as usize);
    }
    for &t in &work.turns.touched.list {
        state.refresh_turn(t as usize);
    }
    work.links.touched.clear();
    work.turns.touched.clear();
}

/// Shifts flow among the paths of one OD pair of `class` and returns its `excess`: the cost
/// of its flow above the cheapest path's, measured before the shifts.
///
/// `reference` is the index of the path the shortest-path search just found. It is almost
/// always the cheapest, so path costs are taken relative to it, and only on the stretches
/// where paths differ: a stretch shared by two paths cancels out of every comparison and of
/// every shift.
pub(super) fn equilibrate_od<V: Vdf, T: Vdf>(
    block: &mut OriginPaths,
    od: usize,
    class: usize,
    reference: usize,
    state: &mut State<V, T>,
    work: &mut Work,
) -> f64 {
    let pce = state.classes[class].pce;
    let OriginPaths { tree, ods } = block;
    let paths = &mut ods[od].paths;
    if paths.len() == 1 {
        return 0.0;
    }

    // Cost of each path minus the reference path's, from the differing stretches only.
    let reference_leaf = paths[reference].leaf;
    work.compared = (u32::MAX, u32::MAX);
    work.path_cost.clear();
    for (i, p) in paths.iter().enumerate() {
        if i == reference {
            work.path_cost.push(0.0);
            continue;
        }
        tree.differing(p.leaf, reference_leaf, &mut work.mine, &mut work.other);
        work.compared = (p.leaf, reference_leaf);
        let (mine, other) = (&work.mine, &work.other);
        work.path_cost.push(
            state.segment_cost(class, &mine.links, &mine.turns)
                - state.segment_cost(class, &other.links, &other.turns),
        );
    }
    let cheapest = (0..paths.len())
        .min_by(|&a, &b| work.path_cost[a].total_cmp(&work.path_cost[b]))
        .expect("an OD pair always has a path");
    let base = work.path_cost[cheapest];
    let excess: f64 = paths
        .iter()
        .zip(&work.path_cost)
        .map(|(p, &cost)| p.flow * (cost - base))
        .sum();

    let cheapest_leaf = paths[cheapest].leaf;
    work.links.touched.clear();
    work.turns.touched.clear();

    let mut moved = 0.0;
    let mut costs_unchanged = true;
    for (i, path) in paths.iter_mut().enumerate() {
        if i == cheapest || path.flow <= 0.0 {
            continue;
        }
        // Only the stretches where this path and the cheapest differ matter.
        // The usual two-path OD pair compares the same two paths here as in the pricing pass.
        if work.compared != (path.leaf, cheapest_leaf) {
            tree.differing(path.leaf, cheapest_leaf, &mut work.mine, &mut work.other);
            work.compared = (path.leaf, cheapest_leaf);
        }
        let (links, turns) = (&work.mine.links[..], &work.mine.turns[..]);
        let (cheap_l, cheap_t) = (&work.other.links[..], &work.other.turns[..]);
        // Until the first shift, costs are exactly what the pricing pass above saw, so its
        // result is reused. After a shift, price both stretches afresh: shifting several
        // paths from one cost snapshot overshoots when they load the same links.
        let gap = if costs_unchanged {
            work.path_cost[i] - base
        } else {
            state.segment_cost(class, links, turns) - state.segment_cost(class, cheap_l, cheap_t)
        };
        if gap <= 0.0 {
            continue;
        }
        work.links.in_cheapest.reset_to(cheap_l);
        work.links.in_other.reset_to(links);
        work.turns.in_cheapest.reset_to(cheap_t);
        work.turns.in_other.reset_to(turns);

        // Newton step: the cost gap over how fast it changes per vehicle shifted. One
        // vehicle of this class changes a volume by `pce`, so the slope of the links and
        // turns the two paths do not share is scaled by it.
        let slope = pce
            * (slope_outside(links, &work.links.in_cheapest, &state.links.derivative)
                + slope_outside(cheap_l, &work.links.in_other, &state.links.derivative)
                + slope_outside(turns, &work.turns.in_cheapest, &state.turns.derivative)
                + slope_outside(cheap_t, &work.turns.in_other, &state.turns.derivative));
        let flow = path.flow;
        let delta = if slope > 0.0 {
            (gap / slope).min(flow)
        } else {
            flow
        };

        let amount = pce * delta;
        let w = &mut work.links;
        shift(
            links,
            &w.in_cheapest,
            &mut state.links.flow,
            &mut w.touched,
            -amount,
        );
        shift(
            cheap_l,
            &w.in_other,
            &mut state.links.flow,
            &mut w.touched,
            amount,
        );
        let w = &mut work.turns;
        shift(
            turns,
            &w.in_cheapest,
            &mut state.turns.flow,
            &mut w.touched,
            -amount,
        );
        shift(
            cheap_t,
            &w.in_other,
            &mut state.turns.flow,
            &mut w.touched,
            amount,
        );

        costs_unchanged = false;
        path.flow -= delta;
        moved += delta;
        refresh_touched(state, work);
    }
    paths[cheapest].flow += moved;
    block.remove_empty_paths(od);
    excess
}
