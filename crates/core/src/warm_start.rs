//! Starting an assignment from the paths of an earlier one.
//!
//! The earlier paths are copied step by step onto the current network. A step survives if its
//! link still exists, the class may use it and the turn onto it is still allowed, so a path
//! survives only if it can be driven from end to end. Every origin-destination pair's old
//! flows are scaled to its current demand. What was on a path that did not survive is *stranded*;
//! the solver puts it on the cheapest path once the surviving flows are loaded.
//!
//! Only the starting point depends on the earlier result, never the equilibrium: a poor match
//! (a wrong link map, a very different demand) costs sweeps, not correctness.

use std::collections::HashMap;

use rayon::prelude::*;

use crate::gradient_projection::ClassSpec;
use crate::path_store::{NO_TURN, OriginPaths, PathStore};
use crate::{Network, SolverError, TurnTable};

/// In [`WarmStart::link_map`], marks a link that no longer exists.
pub const REMOVED_LINK: u32 = u32::MAX;

/// Where to start from: the paths of an earlier result.
#[derive(Debug, Clone, Copy)]
pub struct WarmStart<'a> {
    /// One entry per class of the new assignment: the paths to start it from, or `None` to
    /// start that class from scratch.
    pub paths: &'a [Option<&'a PathStore>],
    /// For every link of the earlier network, its id in the current one or [`REMOVED_LINK`].
    /// `None` means link ids are unchanged. Nodes need no map: a path's origin and
    /// destination follow from its links.
    pub link_map: Option<&'a [u32]>,
}

/// What a warm start could reuse.
#[derive(Debug, Clone, Copy, Default, PartialEq)]
pub struct WarmStartSummary {
    /// Paths taken over from the earlier result, over all classes.
    pub kept_paths: usize,
    /// Trips (in vehicles) that had no usable earlier path, because it was closed or the pair
    /// is new, and started on the cheapest path instead.
    pub reassigned_flow: f64,
}

/// The starting paths of one origin and class. `stranded[od]` is the demand of OD pair `od`
/// that is on no path yet.
#[derive(Default)]
pub(crate) struct StartBlock {
    pub(crate) paths: OriginPaths,
    pub(crate) stranded: Vec<f64>,
}

/// The surviving paths to one destination, as `(last step, flow)` with the old flows.
#[derive(Default)]
struct Carried {
    paths: Vec<(u32, f64)>,
    /// Old flow on the paths that did not survive.
    lost: f64,
}

pub(crate) fn validate(
    warm: &WarmStart,
    num_classes: usize,
    num_links: usize,
) -> Result<(), SolverError> {
    if warm.paths.len() != num_classes {
        return Err(SolverError::InvalidWarmStart {
            reason: "paths needs one entry per class",
        });
    }
    if warm.link_map.is_some_and(|map| {
        map.iter()
            .any(|&l| l != REMOVED_LINK && l as usize >= num_links)
    }) {
        return Err(SolverError::InvalidWarmStart {
            reason: "link_map names a link the network does not have",
        });
    }
    Ok(())
}

/// The starting blocks of one class, indexed by origin node. Without earlier paths the whole
/// demand is stranded.
pub(crate) fn start_blocks(
    network: &Network,
    table: &TurnTable,
    class: &ClassSpec,
    earlier: Option<&PathStore>,
    link_map: Option<&[u32]>,
) -> Vec<StartBlock> {
    let num_links = network.num_links();
    let new_link = |old: u32| -> Option<u32> {
        let link = match link_map {
            Some(map) => *map.get(old as usize)?,
            None => old,
        };
        let usable = (link as usize) < num_links
            && class
                .allowed_links
                .is_none_or(|allowed| allowed[link as usize]);
        usable.then_some(link)
    };
    // The earlier block of every current origin, found through the links that leave it.
    let mut block_of: Vec<Option<&OriginPaths>> = vec![None; network.num_nodes()];
    for block in earlier.iter().flat_map(|store| &store.origins) {
        if let Some(link) = block.first_links().find_map(new_link) {
            block_of[network.from_node(link) as usize].get_or_insert(block);
        }
    }

    block_of
        .into_par_iter()
        .enumerate()
        .map(|(origin, earlier)| {
            let origin = origin as u32;
            let mut start = StartBlock::default();
            let mut carried: HashMap<u32, Carried> = HashMap::new();
            if let Some(block) = earlier {
                let new_step = start.paths.copy_steps(block, |previous, old| {
                    let link = new_link(old)?;
                    let turn = match previous {
                        Some(previous) => table.turn_between(previous, link)? as u32,
                        None if network.from_node(link) == origin => NO_TURN,
                        None => return None,
                    };
                    Some((link, turn))
                });
                carried = carry_paths(block, &new_step, |leaf| {
                    network.to_node(start.paths.last_link(leaf))
                });
            }

            let (destinations, quantities) = class.demand.from_origin(origin);
            for (&dest, &q) in destinations.iter().zip(quantities) {
                if dest == origin || q == 0.0 {
                    continue;
                }
                let od = start.paths.add_od(dest, q);
                let stranded = match carried.get(&dest) {
                    Some(old) => {
                        let total = old.lost + old.paths.iter().map(|p| p.1).sum::<f64>();
                        let scale = q / total;
                        for &(leaf, flow) in &old.paths {
                            start.paths.add_path_at(od, leaf, flow * scale);
                        }
                        old.lost * scale
                    }
                    None => q,
                };
                start.stranded.push(stranded);
            }
            // Steps of closed paths and of pairs without demand are not needed any more.
            start.paths.compact();
            start
        })
        .collect()
}

/// Groups the surviving paths of `block` by their destination on the current network.
fn carry_paths(
    block: &OriginPaths,
    new_step: &[Option<u32>],
    destination: impl Fn(u32) -> u32,
) -> HashMap<u32, Carried> {
    let mut carried: HashMap<u32, Carried> = HashMap::new();
    for od in &block.ods {
        let survivors = || {
            od.paths
                .iter()
                .filter(|p| p.flow > 0.0)
                .filter_map(|p| Some((new_step[p.leaf as usize]?, p.flow)))
        };
        // A pair that lost every path starts like a new one.
        let Some((leaf, _)) = survivors().next() else {
            continue;
        };
        let entry = carried.entry(destination(leaf)).or_default();
        for (leaf, flow) in survivors() {
            // Repeated pairs, or a map that merges links, can give the same path twice.
            match entry.paths.iter_mut().find(|p| p.0 == leaf) {
                Some(same) => same.1 += flow,
                None => entry.paths.push((leaf, flow)),
            }
        }
        entry.lost += od
            .paths
            .iter()
            .filter(|p| new_step[p.leaf as usize].is_none())
            .map(|p| p.flow)
            .sum::<f64>();
    }
    carried
}
