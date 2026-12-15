//! `_Network`: a road network with its delay functions and turn table, from arrays, TNTP or GMNS.

use super::*;

/// A road network with its link delay functions and turn table.
#[pyclass(module = "pytraf._pytraf", name = "_Network", frozen)]
pub(crate) struct Network {
    pub(crate) network: core::Network,
    pub(crate) turns: core::TurnTable,
    pub(crate) link_vdf: core::Bpr,
    pub(crate) turn_vdf: core::Bpr,
    /// Link capacities as given (the delay function keeps only their inverse).
    pub(crate) capacity: Vec<f64>,
    pub(crate) is_endpoint: Vec<bool>,
    /// Set by `from_gmns`: the file's ids, and the nodes of each zone.
    pub(crate) gmns: Option<GmnsMeta>,
}

pub(crate) struct GmnsMeta {
    pub(crate) node_ids: Vec<String>,
    pub(crate) link_ids: Vec<String>,
    pub(crate) is_reverse_copy: Vec<bool>,
    pub(crate) zone_nodes: HashMap<String, Vec<u32>>,
}

/// Turn rows given by the user, one entry per row. NaN means "not set" for the floats.
pub(crate) struct TurnRows {
    pub(crate) from_link: Vec<u32>,
    pub(crate) to_link: Vec<u32>,
    pub(crate) penalty: Vec<f64>,
    pub(crate) banned: Vec<bool>,
    /// free-flow delay, capacity, b, power
    pub(crate) delay: [Vec<f64>; 4],
}

pub(crate) fn optional_column<'py, T: numpy::Element + Copy>(
    dict: &Bound<'py, PyDict>,
    key: &str,
    len: usize,
    default: T,
) -> PyResult<Vec<T>> {
    match dict.get_item(key)? {
        None => Ok(vec![default; len]),
        Some(value) => {
            let array: PyReadonlyArray1<'py, T> = value.extract()?;
            let values = array.as_array().to_vec();
            if values.len() != len {
                return Err(msg(format!(
                    "turns['{key}'] has {} rows, expected {len}",
                    values.len()
                )));
            }
            Ok(values)
        }
    }
}

pub(crate) fn read_turn_rows(dict: &Bound<'_, PyDict>) -> PyResult<TurnRows> {
    let from_link: PyReadonlyArray1<i64> = dict
        .get_item("from_link")?
        .ok_or_else(|| msg("turns needs a 'from_link' column"))?
        .extract()?;
    let to_link: PyReadonlyArray1<i64> = dict
        .get_item("to_link")?
        .ok_or_else(|| msg("turns needs a 'to_link' column"))?
        .extract()?;
    let from_link = to_u32(&from_link, "turns['from_link']")?;
    let to_link = to_u32(&to_link, "turns['to_link']")?;
    if from_link.len() != to_link.len() {
        return Err(msg(
            "turns['from_link'] and turns['to_link'] differ in length",
        ));
    }
    let n = from_link.len();
    Ok(TurnRows {
        penalty: optional_column(dict, "penalty", n, f64::NAN)?,
        banned: optional_column(dict, "banned", n, false)?,
        delay: [
            optional_column(dict, "delay_free_flow", n, f64::NAN)?,
            optional_column(dict, "delay_capacity", n, f64::NAN)?,
            optional_column(dict, "delay_b", n, f64::NAN)?,
            optional_column(dict, "delay_power", n, f64::NAN)?,
        ],
        from_link,
        to_link,
    })
}

#[allow(clippy::too_many_arguments)]
pub(crate) fn build_network(
    num_nodes: usize,
    from_node: &[u32],
    to_node: &[u32],
    free_flow_time: Vec<f64>,
    capacity: Vec<f64>,
    b: Option<Vec<f64>>,
    power: Option<Vec<f64>>,
    is_endpoint: Option<Vec<bool>>,
    turn_rows: Option<TurnRows>,
    allow_u_turns: bool,
) -> PyResult<Network> {
    let n = from_node.len();
    if to_node.len() != n {
        return Err(msg("from_node and to_node differ in length"));
    }
    let edges: Vec<core::Edge> = (0..n)
        .map(|i| core::Edge {
            link_id: i as u32,
            from: from_node[i],
            to: to_node[i],
        })
        .collect();
    let network = core::Network::from_edges(num_nodes, &edges).map_err(err)?;

    let b = b.unwrap_or_else(|| vec![0.15; n]);
    let power = power.unwrap_or_else(|| vec![4.0; n]);
    let link_vdf = core::Bpr::new(free_flow_time, capacity.clone(), b, power).map_err(err)?;
    let is_endpoint = is_endpoint.unwrap_or_else(|| vec![false; num_nodes]);
    if is_endpoint.len() != num_nodes {
        return Err(msg(format!(
            "is_centroid has {} entries, expected {num_nodes}",
            is_endpoint.len()
        )));
    }

    // Bans and penalties go into the table; delay functions are filled in afterwards.
    let mut exceptions = Vec::new();
    if let Some(rows) = &turn_rows {
        for i in 0..rows.from_link.len() {
            let (from_link, to_link) = (rows.from_link[i], rows.to_link[i]);
            let has_penalty = !rows.penalty[i].is_nan();
            let rule = match (rows.banned[i], has_penalty) {
                (true, true) => {
                    return Err(msg(format!(
                        "turn {from_link}->{to_link} is both banned and penalised"
                    )));
                }
                (true, false) => Some(core::TurnRule::Ban),
                (false, true) => Some(core::TurnRule::Penalty(rows.penalty[i])),
                (false, false) => None,
            };
            if let Some(rule) = rule {
                exceptions.push(core::TurnException {
                    from_link,
                    to_link,
                    rule,
                });
            }
        }
    }
    let options = core::TurnOptions { allow_u_turns };
    let turns =
        core::TurnTable::build(&network, &is_endpoint, &exceptions, options).map_err(err)?;

    let nt = turns.num_turns();
    let (mut t0, mut cap, mut tb, mut tp) =
        (vec![0.0; nt], vec![1.0; nt], vec![0.0; nt], vec![1.0; nt]);
    if let Some(rows) = &turn_rows {
        for i in 0..rows.from_link.len() {
            let delay = [
                rows.delay[0][i],
                rows.delay[1][i],
                rows.delay[2][i],
                rows.delay[3][i],
            ];
            let set = delay.iter().filter(|v| !v.is_nan()).count();
            if set == 0 {
                continue;
            }
            let (from_link, to_link) = (rows.from_link[i], rows.to_link[i]);
            if set != 4 {
                return Err(msg(format!(
                    "turn {from_link}->{to_link}: give all of delay_free_flow, delay_capacity, delay_b and delay_power, or none"
                )));
            }
            let id = turns.turn_between(from_link, to_link).ok_or_else(|| {
                msg(format!(
                    "turn {from_link}->{to_link} has a delay function but is not an allowed turn"
                ))
            })?;
            (t0[id], cap[id], tb[id], tp[id]) = (delay[0], delay[1], delay[2], delay[3]);
        }
    }
    let turn_vdf = core::Bpr::new(t0, cap, tb, tp).map_err(err)?;
    Ok(Network {
        network,
        turns,
        link_vdf,
        turn_vdf,
        capacity,
        is_endpoint,
        gmns: None,
    })
}

#[pymethods]
impl Network {
    /// Links and nodes are given by position: links by their place in the arrays, nodes as
    /// `0..num_nodes`. The Python layer translates the caller's ids to positions.
    #[new]
    #[pyo3(signature = (num_nodes, from_node, to_node, free_flow_time, capacity, b=None, power=None, is_centroid=None, turns=None, allow_u_turns=false))]
    #[allow(clippy::too_many_arguments)]
    pub(crate) fn new(
        num_nodes: usize,
        from_node: PyReadonlyArray1<'_, i64>,
        to_node: PyReadonlyArray1<'_, i64>,
        free_flow_time: PyReadonlyArray1<'_, f64>,
        capacity: PyReadonlyArray1<'_, f64>,
        b: Option<PyReadonlyArray1<'_, f64>>,
        power: Option<PyReadonlyArray1<'_, f64>>,
        is_centroid: Option<PyReadonlyArray1<'_, bool>>,
        turns: Option<&Bound<'_, PyDict>>,
        allow_u_turns: bool,
    ) -> PyResult<Network> {
        let rows = turns.map(read_turn_rows).transpose()?;
        build_network(
            num_nodes,
            &to_u32(&from_node, "from_node")?,
            &to_u32(&to_node, "to_node")?,
            free_flow_time.as_array().to_vec(),
            capacity.as_array().to_vec(),
            b.map(|v| v.as_array().to_vec()),
            power.map(|v| v.as_array().to_vec()),
            is_centroid.map(|v| v.as_array().to_vec()),
            rows,
            allow_u_turns,
        )
    }

    /// Reads a TNTP `*_net.tntp` file (nodes are numbered from 0, links keep file order).
    #[staticmethod]
    pub(crate) fn from_tntp(path: &str) -> PyResult<Network> {
        let net = pytraf_io::tntp::read_net(path).map_err(|e| msg(e.to_string()))?;
        let n = net.network.num_links();
        let from: Vec<u32> = (0..n as u32).map(|l| net.network.from_node(l)).collect();
        let to: Vec<u32> = (0..n as u32).map(|l| net.network.to_node(l)).collect();
        build_network(
            net.network.num_nodes(),
            &from,
            &to,
            net.free_flow_time,
            net.capacity,
            Some(net.b),
            Some(net.power),
            Some(net.is_endpoint),
            None,
            false,
        )
    }

    /// Reads a GMNS dataset directory (`node.csv`, `link.csv`, optional `movement.csv`
    /// and `config.csv`). Times are in minutes. See ADR 0009 for the rules.
    #[staticmethod]
    #[pyo3(signature = (path, length_unit=None, speed_unit=None, zone_nodes_are_centroids=false))]
    pub(crate) fn from_gmns(
        path: &str,
        length_unit: Option<String>,
        speed_unit: Option<String>,
        zone_nodes_are_centroids: bool,
    ) -> PyResult<Network> {
        let options = pytraf_io::gmns::GmnsOptions {
            length_unit,
            speed_unit,
            zone_nodes_are_endpoints: zone_nodes_are_centroids,
            ..Default::default()
        };
        let g = pytraf_io::gmns::read_network(path, &options).map_err(|e| msg(e.to_string()))?;
        let n = g.network.num_links();
        let from: Vec<u32> = (0..n as u32).map(|l| g.network.from_node(l)).collect();
        let to: Vec<u32> = (0..n as u32).map(|l| g.network.to_node(l)).collect();
        // Bans and penalties from movement.csv, as the turn rows `build_network` takes.
        let rows = g.turn_exceptions.iter().fold(
            TurnRows {
                from_link: Vec::new(),
                to_link: Vec::new(),
                penalty: Vec::new(),
                banned: Vec::new(),
                delay: [Vec::new(), Vec::new(), Vec::new(), Vec::new()],
            },
            |mut rows, e| {
                rows.from_link.push(e.from_link);
                rows.to_link.push(e.to_link);
                let (banned, penalty) = match e.rule {
                    core::TurnRule::Ban => (true, f64::NAN),
                    core::TurnRule::Penalty(p) => (false, p),
                };
                rows.banned.push(banned);
                rows.penalty.push(penalty);
                for d in &mut rows.delay {
                    d.push(f64::NAN);
                }
                rows
            },
        );
        let mut net = build_network(
            g.network.num_nodes(),
            &from,
            &to,
            g.free_flow_time,
            g.capacity,
            Some(g.b),
            Some(g.power),
            Some(g.is_endpoint),
            Some(rows),
            false,
        )?;
        net.gmns = Some(GmnsMeta {
            node_ids: g.node_ids,
            link_ids: g.link_ids,
            is_reverse_copy: g.is_reverse_copy,
            zone_nodes: g.zone_nodes,
        });
        Ok(net)
    }

    /// The `node_id` of every node in the GMNS files, or None for other networks.
    #[getter]
    pub(crate) fn node_ids(&self) -> Option<Vec<String>> {
        self.gmns.as_ref().map(|g| g.node_ids.clone())
    }

    /// The `link_id` of every link in the file (an undirected link appears twice), or None.
    #[getter]
    pub(crate) fn link_ids(&self) -> Option<Vec<String>> {
        self.gmns.as_ref().map(|g| g.link_ids.clone())
    }

    /// Per link: True for the reverse copy of an undirected GMNS link, or None.
    #[getter]
    pub(crate) fn is_reverse_copy(&self) -> Option<Vec<bool>> {
        self.gmns.as_ref().map(|g| g.is_reverse_copy.clone())
    }

    /// Splits zone-to-zone demand over the nodes of the zones. The zones come as the unique
    /// ids `origin_zones` and `destination_zones`, with a code per row into each. Returns
    /// node positions, flows and the flow of rows whose zone has no node (an error unless
    /// `skip_unknown_zones`).
    #[allow(clippy::type_complexity, clippy::too_many_arguments)]
    pub(crate) fn expand_zones<'py>(
        &self,
        py: Python<'py>,
        origin_zones: Vec<String>,
        destination_zones: Vec<String>,
        origin_codes: PyReadonlyArray1<'py, i64>,
        destination_codes: PyReadonlyArray1<'py, i64>,
        flows: PyReadonlyArray1<'py, f64>,
        skip_unknown_zones: bool,
    ) -> PyResult<(
        Bound<'py, PyArray1<i64>>,
        Bound<'py, PyArray1<i64>>,
        Bound<'py, PyArray1<f64>>,
        f64,
    )> {
        let meta = self
            .gmns
            .as_ref()
            .ok_or_else(|| msg("the network was not read with Network.from_gmns"))?;
        let (oc, dc, q) = (
            origin_codes.as_slice()?,
            destination_codes.as_slice()?,
            flows.as_slice()?,
        );
        // Borrow the zone names: one `&str` per row, no string copies.
        fn zone_names<'a>(zones: &'a [String], codes: &[i64]) -> Option<Vec<&'a str>> {
            codes
                .iter()
                .map(|&c| {
                    let c = usize::try_from(c).ok()?;
                    zones.get(c).map(String::as_str)
                })
                .collect()
        }
        let origins = zone_names(&origin_zones, oc);
        let destinations = zone_names(&destination_zones, dc);
        let (Some(origins), Some(destinations)) = (origins, destinations) else {
            return Err(msg("zone codes out of range"));
        };
        let read = pytraf_io::gmns::expand_zone_rows(
            &origins,
            &destinations,
            q,
            &meta.zone_nodes,
            skip_unknown_zones,
        )
        .map_err(|e| msg(e.to_string()))?;
        let to_i64 = |v: &[u32]| v.iter().map(|&n| i64::from(n)).collect::<Vec<_>>();
        Ok((
            to_i64(&read.demand.origins).into_pyarray(py),
            to_i64(&read.demand.destinations).into_pyarray(py),
            read.demand.flows.into_pyarray(py),
            read.skipped_flow,
        ))
    }

    #[getter]
    pub(crate) fn num_nodes(&self) -> usize {
        self.network.num_nodes()
    }

    #[getter]
    pub(crate) fn num_links(&self) -> usize {
        self.network.num_links()
    }

    #[getter]
    pub(crate) fn num_turns(&self) -> usize {
        self.turns.num_turns()
    }

    /// Capacity per link.
    #[getter]
    pub(crate) fn capacity<'py>(&self, py: Python<'py>) -> Bound<'py, PyArray1<f64>> {
        self.capacity.clone().into_pyarray(py)
    }

    #[getter]
    pub(crate) fn is_centroid<'py>(&self, py: Python<'py>) -> Bound<'py, PyArray1<bool>> {
        self.is_endpoint.clone().into_pyarray(py)
    }

    /// Per link: from-node and to-node ids.
    pub(crate) fn link_nodes<'py>(
        &self,
        py: Python<'py>,
    ) -> (Bound<'py, PyArray1<u32>>, Bound<'py, PyArray1<u32>>) {
        let n = self.network.num_links() as u32;
        let from = (0..n)
            .map(|l| self.network.from_node(l))
            .collect::<Vec<_>>();
        let to = (0..n).map(|l| self.network.to_node(l)).collect::<Vec<_>>();
        (from.into_pyarray(py), to.into_pyarray(py))
    }

    /// Per turn id: the incoming and outgoing link. Use this to see which turns exist.
    pub(crate) fn turn_links<'py>(
        &self,
        py: Python<'py>,
    ) -> (Bound<'py, PyArray1<u32>>, Bound<'py, PyArray1<u32>>) {
        let n = self.turns.num_turns();
        let from = (0..n).map(|t| self.turns.from_link(t)).collect::<Vec<_>>();
        let to = (0..n).map(|t| self.turns.to_link(t)).collect::<Vec<_>>();
        (from.into_pyarray(py), to.into_pyarray(py))
    }

    pub(crate) fn __repr__(&self) -> String {
        format!(
            "_Network(nodes={}, links={}, turns={})",
            self.network.num_nodes(),
            self.network.num_links(),
            self.turns.num_turns()
        )
    }
}
