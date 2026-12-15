//! The shortest path search of a sweep: finds each OD pair's cheapest path and whether it is new.

use super::*;

/// Marks "this OD pair's shortest path is not in its path set yet".
pub(super) const NEW_PATH: u32 = u32::MAX;

/// The shortest path found for one OD pair: either already in the path set (at `existing`)
/// or new, with its ids in the owning [`Discovery`]'s buffers.
pub(super) struct Found {
    pub(super) class: u32,
    pub(super) od: u32,
    pub(super) existing: u32,
    pub(super) link_start: u32,
    pub(super) len: u32,
    pub(super) turn_start: u32,
}

/// What a shortest-path search from one origin found, for every OD pair of every class,
/// in (class, OD index) order.
#[derive(Default)]
pub(super) struct Discovery {
    pub(super) links: Vec<u32>,
    pub(super) turns: Vec<u32>,
    pub(super) entries: Vec<Found>,
}

/// Per-thread scratch space for [`discover`].
pub(super) struct Searcher {
    pub(super) search: TurnSearch,
    pub(super) path: Vec<u32>,
    pub(super) path_turns: Vec<u32>,
}

impl Searcher {
    pub(super) fn new(network: &Network) -> Searcher {
        Searcher {
            search: TurnSearch::new(network),
            path: Vec::new(),
            path_turns: Vec::new(),
        }
    }
}

/// Searches from `origin` for every class and notes each destination's shortest path, and
/// whether its OD pair's path set already has it. Reads the stores; changes nothing.
pub(super) fn discover(
    network: &Network,
    table: &TurnTable,
    class_costs: &[Vec<f64>],
    turn_cost: &[f64],
    stores: &[PathStore],
    origin: u32,
    searcher: &mut Searcher,
) -> Result<Discovery, SolverError> {
    let Searcher {
        search,
        path,
        path_turns,
    } = searcher;
    let mut found = Discovery::default();
    for (k, store) in stores.iter().enumerate() {
        let block = &store.origins[origin as usize];
        if block.ods.is_empty() {
            continue;
        }
        search.run(network, table, &class_costs[k], turn_cost, origin);
        for (od, pair) in block.ods.iter().enumerate() {
            if !search.path_into(pair.dest, path) {
                return Err(SolverError::ClassUnreachable {
                    class: k,
                    origin,
                    destination: pair.dest,
                });
            }
            let mut entry = Found {
                class: k as u32,
                od: od as u32,
                existing: NEW_PATH,
                link_start: 0,
                len: 0,
                turn_start: 0,
            };
            match block.find_path(od, path) {
                Some(index) => entry.existing = index as u32,
                None => {
                    assert!(
                        table.path_turns_into(path, path_turns),
                        "search paths follow table turns"
                    );
                    entry.link_start = found.links.len() as u32;
                    entry.len = path.len() as u32;
                    entry.turn_start = found.turns.len() as u32;
                    found.links.extend_from_slice(path);
                    found.turns.extend_from_slice(path_turns);
                }
            }
            found.entries.push(entry);
        }
    }
    Ok(found)
}
