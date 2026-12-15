//! `assign`: checks the arguments, runs the solver with the GIL released, and reports errors.

use super::*;

pub(crate) fn parse_order(order: &str, seed: u64) -> PyResult<core::OriginOrder> {
    Ok(match order {
        "fixed" => core::OriginOrder::Fixed,
        "shuffle" => core::OriginOrder::Shuffle { seed },
        "alternate" => core::OriginOrder::Alternate,
        "largest_gap" => core::OriginOrder::LargestGapFirst,
        "largest_demand" => core::OriginOrder::LargestDemandFirst,
        "smallest_demand" => core::OriginOrder::SmallestDemandFirst,
        other => {
            return Err(msg(format!(
                "unknown order '{other}': use fixed, shuffle, alternate, largest_gap, largest_demand or smallest_demand"
            )));
        }
    })
}

/// One class as given to `assign`: a `_TrafficClass`.
pub(crate) fn extract_class(item: &Bound<'_, PyAny>) -> PyResult<Py<TrafficClass>> {
    item.extract::<Py<TrafficClass>>()
        .map_err(|_| msg("classes must be a list of _TrafficClass"))
}

#[pyfunction]
#[allow(clippy::too_many_arguments)]
#[pyo3(signature = (network, classes, *, gap=1e-6, max_iter=200, order="fixed", seed=0, chunk_size=0, threads=None, link_preload=None, turn_preload=None, unreachable="error", warm_start=None, link_map=None, node_labels=None))]
pub(crate) fn assign(
    py: Python<'_>,
    network: Py<Network>,
    classes: &Bound<'_, PyAny>,
    gap: f64,
    max_iter: usize,
    order: &str,
    seed: u64,
    chunk_size: usize,
    threads: Option<usize>,
    link_preload: Option<PyReadonlyArray1<'_, f64>>,
    turn_preload: Option<PyReadonlyArray1<'_, f64>>,
    unreachable: &str,
    warm_start: Option<PyRef<'_, AssignResult>>,
    link_map: Option<PyReadonlyArray1<'_, i64>>,
    node_labels: Option<Bound<'_, PyAny>>,
) -> PyResult<AssignResult> {
    let labels = node_labels.as_ref();
    let skip_unreachable = match unreachable {
        "error" => false,
        "skip" => true,
        other => {
            return Err(msg(format!(
                "unreachable must be 'error' or 'skip', not '{other}'"
            )));
        }
    };
    let items: Vec<Bound<'_, PyAny>> = match classes.cast::<PyList>() {
        Ok(list) => list.iter().collect(),
        Err(_) => vec![classes.clone()],
    };
    if items.is_empty() {
        return Err(msg("assign needs at least one class"));
    }
    let class_objects: Vec<Py<TrafficClass>> =
        items.iter().map(extract_class).collect::<PyResult<_>>()?;
    let class_refs: Vec<PyRef<'_, TrafficClass>> =
        class_objects.iter().map(|c| c.bind(py).borrow()).collect();
    let demand_refs: Vec<PyRef<'_, Demand>> = class_refs
        .iter()
        .map(|c| c.demand.bind(py).borrow())
        .collect();
    let class_names: Vec<String> = class_refs
        .iter()
        .enumerate()
        .map(|(k, c)| c.name.clone().unwrap_or_else(|| k.to_string()))
        .collect();

    let base_specs: Vec<core::ClassSpec<'_>> = class_refs
        .iter()
        .zip(&demand_refs)
        .map(|(class, demand)| core::ClassSpec {
            demand: &demand.od,
            pce: class.pce,
            extra_link_cost: class.extra_link_cost.as_deref(),
            allowed_links: class.allowed_links.as_deref(),
        })
        .collect();
    let options = build_options(gap, max_iter, order, seed, chunk_size)?;
    let pool = build_pool(threads)?;

    let net_ref = network.bind(py).borrow();
    let net: &Network = &net_ref;
    let link_preload = preload(link_preload, net.network.num_links(), "link_preload")?;
    let turn_preload = preload(turn_preload, net.turns.num_turns(), "turn_preload")?;

    // The Python layer always matches the links by id and passes `link_map` with `warm_start`.
    let (warm_paths, link_map) = match (&warm_start, link_map) {
        (Some(earlier), Some(map)) => (
            warm_paths(earlier, &class_names)?,
            warm_link_map(&earlier.network.bind(py).borrow(), net, &map)?,
        ),
        (None, None) => (Vec::new(), Vec::new()),
        (Some(_), None) => return Err(msg("warm_start needs link_map")),
        (None, Some(_)) => return Err(msg("link_map needs warm_start")),
    };
    let warm = warm_start.is_some().then(|| core::WarmStart {
        paths: &warm_paths,
        link_map: Some(&link_map),
    });

    let unrouted = if skip_unreachable {
        let find = || core::find_unrouted(&net.network, &net.turns, &base_specs);
        py.detach(|| match &pool {
            Some(pool) => pool.install(find),
            None => find(),
        })
        .map_err(err)?
    } else {
        Vec::new()
    };
    let routable: Vec<Option<core::OdDemand>> = (0..base_specs.len())
        .map(|k| {
            let dropped: HashSet<(u32, u32)> = unrouted
                .iter()
                .filter(|u| u.class == k)
                .map(|u| (u.origin, u.destination))
                .collect();
            (!dropped.is_empty()).then(|| {
                base_specs[k]
                    .demand
                    .retain(|o, d| !dropped.contains(&(o, d)))
            })
        })
        .collect();
    let specs: Vec<core::ClassSpec<'_>> = base_specs
        .iter()
        .zip(&routable)
        .map(|(spec, kept)| core::ClassSpec {
            demand: kept.as_ref().unwrap_or(spec.demand),
            ..*spec
        })
        .collect();

    let solved = if link_preload.is_none() && turn_preload.is_none() {
        solve(
            py,
            &pool,
            net,
            &class_names,
            &net.link_vdf,
            &net.turn_vdf,
            &specs,
            options,
            warm.as_ref(),
            labels,
        )?
    } else {
        // A missing preload is zero; adding zero leaves the delays unchanged.
        let links = link_preload
            .clone()
            .unwrap_or_else(|| vec![0.0; net.network.num_links()]);
        let turns = turn_preload
            .clone()
            .unwrap_or_else(|| vec![0.0; net.turns.num_turns()]);
        solve(
            py,
            &pool,
            net,
            &class_names,
            &core::Preloaded::new(&net.link_vdf, &links),
            &core::Preloaded::new(&net.turn_vdf, &turns),
            &specs,
            options,
            warm.as_ref(),
            labels,
        )?
    };
    drop(net_ref);
    Ok(AssignResult {
        network,
        classes: solved.result.classes,
        class_names,
        link_volume: solved.result.link_volume,
        turn_volume: solved.result.turn_volume,
        link_time: solved.link_time,
        turn_time: solved.turn_time,
        link_preload,
        turn_preload,
        iterations: solved.result.iterations,
        relative_gap: solved.result.relative_gap,
        converged: solved.result.converged,
        sweep_gaps: solved.result.sweep_gaps,
        objective: (specs.len() == 1 && specs[0].pce == 1.0).then_some(solved.objective),
        times: solved.result.times,
        warm_start: solved.result.warm_start,
        unrouted,
    })
}

/// The paths each class starts from: those of the earlier class with the same name.
pub(crate) fn warm_paths<'a>(
    earlier: &'a AssignResult,
    class_names: &[String],
) -> PyResult<Vec<Option<&'a core::PathStore>>> {
    let paths: Vec<Option<&core::PathStore>> = class_names
        .iter()
        .map(|name| {
            let k = earlier.class_names.iter().position(|n| n == name)?;
            Some(&earlier.classes[k].paths)
        })
        .collect();
    if paths.iter().all(Option::is_none) {
        return Err(msg(format!(
            "warm_start has no class in common with this assignment: its classes are {:?}, these are {class_names:?}",
            earlier.class_names
        )));
    }
    Ok(paths)
}

/// Checks `link_map` (the new position of each link of the earlier network, -1 if removed)
/// and converts it for the core.
pub(crate) fn warm_link_map(
    earlier: &Network,
    current: &Network,
    map: &PyReadonlyArray1<'_, i64>,
) -> PyResult<Vec<u32>> {
    let (old, new) = (earlier.network.num_links(), current.network.num_links());
    let map = map.as_array();
    if map.len() != old {
        return Err(msg(format!(
            "link_map has {} entries, expected one per link of the earlier network ({old})",
            map.len()
        )));
    }
    map.iter()
        .map(|&l| match l {
            -1 => Ok(core::REMOVED_LINK),
            l if l >= 0 && (l as usize) < new => Ok(l as u32),
            l => Err(msg(format!(
                "link_map: {l} is not a link of this network (0 to {}) or -1",
                new as i64 - 1
            ))),
        })
        .collect()
}

/// A preload argument as a vector of `expected` non-negative volumes.
pub(crate) fn preload(
    values: Option<PyReadonlyArray1<'_, f64>>,
    expected: usize,
    what: &str,
) -> PyResult<Option<Vec<f64>>> {
    let Some(values) = values else {
        return Ok(None);
    };
    let values = values.as_array().to_vec();
    if values.len() != expected {
        return Err(msg(format!(
            "{what} has {} entries, expected {expected}",
            values.len()
        )));
    }
    if values.iter().any(|v| !(v.is_finite() && *v >= 0.0)) {
        return Err(msg(format!("{what} must be finite and non-negative")));
    }
    Ok(Some(values))
}

pub(crate) struct Solved {
    pub(crate) result: core::MultiClassResult,
    pub(crate) link_time: Vec<f64>,
    pub(crate) turn_time: Vec<f64>,
    /// The Beckmann objective; meaningful only for a single class with PCE 1.
    pub(crate) objective: f64,
}

/// Turns a solver failure into a Python error. For demand no allowed path serves, it names
/// the offending origin-destination pairs rather than only the first one found.
pub(crate) fn solver_error(
    error: core::SolverError,
    net: &Network,
    specs: &[core::ClassSpec<'_>],
    class_names: &[String],
    labels: Option<&Bound<'_, PyAny>>,
) -> PyErr {
    // The caller's id of a node position, or the position when no ids were given.
    let label = |position: u32| -> String {
        labels
            .and_then(|l| l.get_item(position as usize).ok())
            .and_then(|id| id.repr().ok())
            .map_or_else(|| position.to_string(), |text| text.to_string())
    };
    if matches!(error, core::SolverError::ClassUnreachable { .. })
        && let Ok(all) = core::find_unrouted(&net.network, &net.turns, specs)
        && !all.is_empty()
    {
        let total: f64 = all.iter().map(|u| u.flow).sum();
        let shown: Vec<String> = all
            .iter()
            .take(5)
            .map(|u| {
                format!(
                    "{} -> {} (class {}, {} trips)",
                    label(u.origin),
                    label(u.destination),
                    class_names[u.class],
                    u.flow
                )
            })
            .collect();
        let more = match all.len().saturating_sub(5) {
            0 => String::new(),
            n => format!(", and {n} more"),
        };
        return msg(format!(
            "no allowed path serves {} origin-destination pair(s) carrying {total} trips: {}{more}. \
             Pass unreachable='skip' to leave them out and report them in result.unrouted.",
            all.len(),
            shown.join(", ")
        ));
    }
    err(error)
}

/// Runs the solver with the GIL released, then evaluates times and the objective with the
/// same delay functions.
#[allow(clippy::too_many_arguments)]
pub(crate) fn solve<V: core::Vdf + Sync, T: core::Vdf + Sync>(
    py: Python<'_>,
    pool: &Option<rayon::ThreadPool>,
    net: &Network,
    class_names: &[String],
    link_vdf: &V,
    turn_vdf: &T,
    specs: &[core::ClassSpec<'_>],
    options: core::GradientProjectionOptions,
    warm: Option<&core::WarmStart<'_>>,
    labels: Option<&Bound<'_, PyAny>>,
) -> PyResult<Solved> {
    let (network, turns) = (&net.network, &net.turns);
    let run = || match warm {
        Some(warm) => core::gradient_projection_multiclass_from(
            network, turns, link_vdf, turn_vdf, specs, options, warm,
        ),
        None => {
            core::gradient_projection_multiclass(network, turns, link_vdf, turn_vdf, specs, options)
        }
    };
    let result = py
        .detach(|| match pool {
            Some(pool) => pool.install(run),
            None => run(),
        })
        .map_err(|e| solver_error(e, net, specs, class_names, labels))?;

    let link_time: Vec<f64> = (0..net.network.num_links())
        .map(|l| link_vdf.cost_at(l, result.link_volume[l]))
        .collect();
    let turn_time: Vec<f64> = (0..net.turns.num_turns())
        .map(|t| net.turns.penalty(t) + turn_vdf.cost_at(t, result.turn_volume[t]))
        .collect();
    let objective = core::beckmann_objective(
        &net.turns,
        link_vdf,
        turn_vdf,
        &result.link_volume,
        &result.turn_volume,
    );
    Ok(Solved {
        result,
        link_time,
        turn_time,
        objective,
    })
}

pub(crate) fn build_options(
    gap: f64,
    max_iter: usize,
    order: &str,
    seed: u64,
    chunk_size: usize,
) -> PyResult<core::GradientProjectionOptions> {
    Ok(core::GradientProjectionOptions {
        max_iterations: max_iter,
        gap_tolerance: gap,
        origin_order: parse_order(order, seed)?,
        chunk_size,
    })
}

pub(crate) fn build_pool(threads: Option<usize>) -> PyResult<Option<rayon::ThreadPool>> {
    threads
        .map(|n| {
            if n == 0 {
                return Err(msg("threads must be at least 1"));
            }
            rayon::ThreadPoolBuilder::new()
                .num_threads(n)
                .build()
                .map_err(err)
        })
        .transpose()
}
