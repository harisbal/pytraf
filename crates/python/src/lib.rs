//! Python bindings for PyTraf. The Rust types here are private and work on positions
//! (`_Network`, `_Demand`, `_TrafficClass`); the public classes, id handling and DataFrame
//! support live in `python/pytraf/`.

use std::collections::{HashMap, HashSet};
use std::fmt::Debug;

use numpy::{IntoPyArray, PyArray1, PyReadonlyArray1};
use pyo3::exceptions::{PyIndexError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};

use pytraf_core as core;

mod assign;
mod demand;
mod network;
mod result;

use demand::*;
use network::*;
use result::*;

fn err(e: impl Debug) -> PyErr {
    PyValueError::new_err(format!("{e:?}"))
}

fn msg(text: impl Into<String>) -> PyErr {
    PyValueError::new_err(text.into())
}

fn to_u32(values: &PyReadonlyArray1<'_, i64>, what: &str) -> PyResult<Vec<u32>> {
    values
        .as_array()
        .iter()
        .map(|&v| u32::try_from(v).map_err(|_| msg(format!("{what}: {v} is not a valid id"))))
        .collect()
}

#[pymodule]
fn _pytraf(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("__version__", env!("CARGO_PKG_VERSION"))?;
    m.add_class::<Network>()?;
    m.add_class::<Demand>()?;
    m.add_class::<TrafficClass>()?;
    m.add_class::<AssignResult>()?;
    m.add_function(wrap_pyfunction!(assign::assign, m)?)?;
    m.add_function(wrap_pyfunction!(demand::read_tntp_trips, m)?)?;
    m.add_function(wrap_pyfunction!(demand::read_gmns_zone_rows, m)?)?;
    Ok(())
}
