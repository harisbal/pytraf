//! `_RawResult`: the solver's result on positions, as NumPy arrays.

use super::*;

#[pyclass(module = "pytraf._pytraf", name = "_RawResult", frozen)]
pub(crate) struct AssignResult {
    /// The network the result belongs to, for the tables built in Python.
    pub(crate) network: Py<Network>,
    pub(crate) classes: Vec<core::ClassResult>,
    pub(crate) class_names: Vec<String>,
    pub(crate) link_volume: Vec<f64>,
    pub(crate) turn_volume: Vec<f64>,
    /// Travel time per link and per turn at the final volumes (preload included).
    pub(crate) link_time: Vec<f64>,
    pub(crate) turn_time: Vec<f64>,
    /// The fixed volumes passed to `assign`, if any.
    pub(crate) link_preload: Option<Vec<f64>>,
    pub(crate) turn_preload: Option<Vec<f64>>,
    pub(crate) iterations: usize,
    pub(crate) relative_gap: f64,
    pub(crate) converged: bool,
    pub(crate) sweep_gaps: Vec<f64>,
    pub(crate) objective: Option<f64>,
    pub(crate) times: core::PhaseTimes,
    pub(crate) warm_start: Option<core::WarmStartSummary>,
    /// Demand dropped by `unreachable="skip"`.
    pub(crate) unrouted: Vec<core::Unrouted>,
}

impl AssignResult {
    pub(crate) fn class(&self, index: usize) -> PyResult<&core::ClassResult> {
        self.classes.get(index).ok_or_else(|| {
            PyIndexError::new_err(format!(
                "class {index} out of range ({} classes)",
                self.classes.len()
            ))
        })
    }
}

#[pymethods]
impl AssignResult {
    /// PCE-weighted volume per link (what travel times depend on).
    #[getter]
    pub(crate) fn link_volume<'py>(&self, py: Python<'py>) -> Bound<'py, PyArray1<f64>> {
        self.link_volume.clone().into_pyarray(py)
    }

    #[getter]
    pub(crate) fn turn_volume<'py>(&self, py: Python<'py>) -> Bound<'py, PyArray1<f64>> {
        self.turn_volume.clone().into_pyarray(py)
    }

    /// Vehicles of the first class per link.
    #[getter]
    pub(crate) fn link_flow<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyArray1<f64>>> {
        Ok(self.class(0)?.link_flow.clone().into_pyarray(py))
    }

    #[getter]
    pub(crate) fn turn_flow<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyArray1<f64>>> {
        Ok(self.class(0)?.turn_flow.clone().into_pyarray(py))
    }

    /// Vehicles of each class per link, as a list of arrays.
    #[getter]
    pub(crate) fn class_link_flow<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyList>> {
        PyList::new(
            py,
            self.classes
                .iter()
                .map(|c| c.link_flow.clone().into_pyarray(py)),
        )
    }

    #[getter]
    pub(crate) fn class_turn_flow<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyList>> {
        PyList::new(
            py,
            self.classes
                .iter()
                .map(|c| c.turn_flow.clone().into_pyarray(py)),
        )
    }

    #[getter]
    pub(crate) fn relative_gap(&self) -> f64 {
        self.relative_gap
    }

    #[getter]
    pub(crate) fn iterations(&self) -> usize {
        self.iterations
    }

    #[getter]
    pub(crate) fn converged(&self) -> bool {
        self.converged
    }

    #[getter]
    pub(crate) fn sweep_gaps<'py>(&self, py: Python<'py>) -> Bound<'py, PyArray1<f64>> {
        self.sweep_gaps.clone().into_pyarray(py)
    }

    /// Seconds spent per phase: `shortest_paths`, `flow_updates`, `sweep_rebuild`,
    /// `gap_checks`, `initial_assignment`.
    #[getter]
    pub(crate) fn times<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyDict>> {
        let out = PyDict::new(py);
        out.set_item("initial_assignment", self.times.initial_assignment)?;
        out.set_item("shortest_paths", self.times.shortest_paths)?;
        out.set_item("flow_updates", self.times.flow_updates)?;
        out.set_item("sweep_rebuild", self.times.sweep_rebuild)?;
        out.set_item("gap_checks", self.times.gap_checks)?;
        Ok(out)
    }

    /// `(kept paths, reassigned trips)` of a warm start, or None.
    #[getter]
    pub(crate) fn warm_start(&self) -> Option<(usize, f64)> {
        self.warm_start.map(|w| (w.kept_paths, w.reassigned_flow))
    }

    /// The fixed volume per link passed to `assign` as `link_preload`, or None.
    #[getter]
    pub(crate) fn link_preload<'py>(&self, py: Python<'py>) -> Option<Bound<'py, PyArray1<f64>>> {
        self.link_preload.clone().map(|v| v.into_pyarray(py))
    }

    /// The fixed volume per turn passed to `assign` as `turn_preload`, or None.
    #[getter]
    pub(crate) fn turn_preload<'py>(&self, py: Python<'py>) -> Option<Bound<'py, PyArray1<f64>>> {
        self.turn_preload.clone().map(|v| v.into_pyarray(py))
    }

    /// Travel time per link at the final volumes, preload included.
    #[getter]
    pub(crate) fn link_time<'py>(&self, py: Python<'py>) -> Bound<'py, PyArray1<f64>> {
        self.link_time.clone().into_pyarray(py)
    }

    /// Travel time per turn (fixed penalty plus delay) at the final volumes.
    #[getter]
    pub(crate) fn turn_time<'py>(&self, py: Python<'py>) -> Bound<'py, PyArray1<f64>> {
        self.turn_time.clone().into_pyarray(py)
    }

    /// One name per class: the `TrafficClass` name, or its position.
    #[getter]
    pub(crate) fn class_names(&self) -> Vec<String> {
        self.class_names.clone()
    }

    /// The network that was assigned.
    #[getter]
    pub(crate) fn network(&self, py: Python<'_>) -> Py<Network> {
        self.network.clone_ref(py)
    }

    /// Beckmann objective; only defined for a single class with PCE 1, otherwise `None`.
    #[getter]
    pub(crate) fn objective(&self) -> Option<f64> {
        self.objective
    }

    /// Every path of a class as flat arrays: `origin`, `destination`, `flow` and `time`
    /// (one entry per path), `link_offsets` (one more entry) and `links` (all link ids back
    /// to back).
    #[pyo3(signature = (class_index=0))]
    pub(crate) fn paths<'py>(
        &self,
        py: Python<'py>,
        class_index: usize,
    ) -> PyResult<Bound<'py, PyDict>> {
        let class = self.class(class_index)?;
        let (mut origin, mut dest, mut flow) = (Vec::new(), Vec::new(), Vec::new());
        let mut time = Vec::new();
        let mut offsets: Vec<i64> = vec![0];
        let mut links: Vec<u32> = Vec::new();
        for (o, d, path_links, path_turns, f) in class.paths.iter_with_turns() {
            origin.push(o);
            dest.push(d);
            flow.push(f);
            time.push(
                path_links
                    .iter()
                    .map(|&l| self.link_time[l as usize])
                    .sum::<f64>()
                    + path_turns
                        .iter()
                        .map(|&t| self.turn_time[t as usize])
                        .sum::<f64>(),
            );
            links.extend_from_slice(&path_links);
            offsets.push(links.len() as i64);
        }
        let out = PyDict::new(py);
        out.set_item("origin", origin.into_pyarray(py))?;
        out.set_item("destination", dest.into_pyarray(py))?;
        out.set_item("flow", flow.into_pyarray(py))?;
        out.set_item("time", time.into_pyarray(py))?;
        out.set_item("link_offsets", offsets.into_pyarray(py))?;
        out.set_item("links", links.into_pyarray(py))?;
        Ok(out)
    }

    /// Trips per class that `unreachable="skip"` left out because no allowed path joins
    /// their origin and destination.
    #[getter]
    pub(crate) fn unrouted_flow(&self) -> Vec<f64> {
        let mut totals = vec![0.0; self.classes.len()];
        for u in &self.unrouted {
            totals[u.class] += u.flow;
        }
        totals
    }

    /// The dropped demand as flat arrays: `class_index`, `origin`, `destination`, `flow`.
    pub(crate) fn unrouted<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyDict>> {
        let out = PyDict::new(py);
        let class: Vec<i64> = self.unrouted.iter().map(|u| u.class as i64).collect();
        let origin: Vec<i64> = self.unrouted.iter().map(|u| i64::from(u.origin)).collect();
        let dest: Vec<i64> = self
            .unrouted
            .iter()
            .map(|u| i64::from(u.destination))
            .collect();
        let flow: Vec<f64> = self.unrouted.iter().map(|u| u.flow).collect();
        out.set_item("class_index", class.into_pyarray(py))?;
        out.set_item("origin", origin.into_pyarray(py))?;
        out.set_item("destination", dest.into_pyarray(py))?;
        out.set_item("flow", flow.into_pyarray(py))?;
        Ok(out)
    }

    pub(crate) fn __repr__(&self) -> String {
        format!(
            "AssignResult(converged={}, iterations={}, relative_gap={:.3e}, classes={})",
            if self.converged { "True" } else { "False" },
            self.iterations,
            self.relative_gap,
            self.classes.len()
        )
    }
}
