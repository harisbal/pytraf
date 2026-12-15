//! `_Demand` and `_TrafficClass`, and the readers for TNTP and GMNS demand files.

use super::*;

/// Trips between node positions, in long format.
#[pyclass(module = "pytraf._pytraf", name = "_Demand", frozen)]
pub(crate) struct Demand {
    pub(crate) od: core::OdDemand,
    pub(crate) num_nodes: usize,
}

#[pymethods]
impl Demand {
    #[new]
    pub(crate) fn new(
        num_nodes: usize,
        origins: PyReadonlyArray1<'_, i64>,
        destinations: PyReadonlyArray1<'_, i64>,
        flows: PyReadonlyArray1<'_, f64>,
    ) -> PyResult<Demand> {
        let od = core::OdDemand::from_triples(
            num_nodes,
            &to_u32(&origins, "origins")?,
            &to_u32(&destinations, "destinations")?,
            flows.as_slice()?,
        )
        .map_err(err)?;
        Ok(Demand { od, num_nodes })
    }

    #[getter]
    pub(crate) fn num_nodes(&self) -> usize {
        self.num_nodes
    }

    pub(crate) fn total(&self) -> f64 {
        self.od.total()
    }

    pub(crate) fn __repr__(&self) -> String {
        format!(
            "_Demand(nodes={}, total={})",
            self.num_nodes,
            self.od.total()
        )
    }
}

pub(crate) type IntTriples<'py> = (
    Bound<'py, PyArray1<i64>>,
    Bound<'py, PyArray1<i64>>,
    Bound<'py, PyArray1<f64>>,
);
pub(crate) type ZoneTriples<'py> = (Vec<String>, Vec<String>, Bound<'py, PyArray1<f64>>);

/// Reads a TNTP `*_trips.tntp` file as `(origins, destinations, flows)`; nodes are numbered
/// from 0.
#[pyfunction]
pub(crate) fn read_tntp_trips<'py>(py: Python<'py>, path: &str) -> PyResult<IntTriples<'py>> {
    let trips = pytraf_io::tntp::read_trips(path).map_err(|e| msg(e.to_string()))?;
    let to_i64 = |v: &[u32]| v.iter().map(|&n| i64::from(n)).collect::<Vec<_>>();
    Ok((
        to_i64(&trips.origins).into_pyarray(py),
        to_i64(&trips.destinations).into_pyarray(py),
        trips.flows.into_pyarray(py),
    ))
}

/// Reads a zone-to-zone GMNS demand file as `(origin zones, destination zones, flows)`,
/// without a network. Zones are looked up in `assign`.
#[pyfunction]
pub(crate) fn read_gmns_zone_rows<'py>(
    py: Python<'py>,
    path: &str,
    origin: &str,
    destination: &str,
    flow: &str,
) -> PyResult<ZoneTriples<'py>> {
    let options = pytraf_io::gmns::DemandOptions {
        origin: origin.to_string(),
        destination: destination.to_string(),
        flow: flow.to_string(),
        skip_unknown_zones: false,
    };
    let rows = pytraf_io::gmns::read_zone_rows(path, &options).map_err(|e| msg(e.to_string()))?;
    Ok((rows.origins, rows.destinations, rows.flows.into_pyarray(py)))
}

/// One traffic class on positions: demand plus how its vehicles load and move.
#[pyclass(module = "pytraf._pytraf", name = "_TrafficClass", frozen)]
pub(crate) struct TrafficClass {
    pub(crate) demand: Py<Demand>,
    /// Used to label the class in result tables; defaults to its position.
    pub(crate) name: Option<String>,
    pub(crate) pce: f64,
    pub(crate) extra_link_cost: Option<Vec<f64>>,
    pub(crate) allowed_links: Option<Vec<bool>>,
}

#[pymethods]
impl TrafficClass {
    #[new]
    #[pyo3(signature = (demand, pce=1.0, extra_link_cost=None, allowed_links=None, name=None))]
    pub(crate) fn new(
        demand: Py<Demand>,
        pce: f64,
        extra_link_cost: Option<PyReadonlyArray1<'_, f64>>,
        allowed_links: Option<PyReadonlyArray1<'_, bool>>,
        name: Option<String>,
    ) -> TrafficClass {
        TrafficClass {
            demand,
            name,
            pce,
            extra_link_cost: extra_link_cost.map(|v| v.as_array().to_vec()),
            allowed_links: allowed_links.map(|v| v.as_array().to_vec()),
        }
    }
}
