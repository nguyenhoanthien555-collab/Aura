use std::time::Duration;

use pyo3::exceptions::{PyRuntimeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::PyBytes;

use crate::pcm::pcm16_le;
use crate::wasapi;

#[pyfunction]
fn input_available(py: Python<'_>) -> bool {
    py.detach(wasapi::input_available)
}

#[pyfunction]
fn capture_pcm16(py: Python<'_>, seconds: f64) -> PyResult<Bound<'_, PyBytes>> {
    let duration = Duration::try_from_secs_f64(seconds)
        .map_err(|_| PyValueError::new_err("invalid microphone duration"))?;
    let data = py
        .detach(|| wasapi::capture_default(duration).map(|samples| pcm16_le(&samples)))
        .map_err(|error| match error {
            wasapi::CaptureError::InvalidDuration => PyValueError::new_err(error.to_string()),
            _ => PyRuntimeError::new_err("native microphone capture failed"),
        })?;
    Ok(PyBytes::new(py, &data))
}

#[pymodule]
#[pyo3(name = "_native")]
fn native(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(input_available, module)?)?;
    module.add_function(wrap_pyfunction!(capture_pcm16, module)?)
}
