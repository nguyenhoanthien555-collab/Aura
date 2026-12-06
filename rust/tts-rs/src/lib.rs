//! Python bindings for `voice/tts/`: generated from the signatures in `port.rs` by rust-anything.
//! Regenerate with `rust-anything refresh` after changing them.

use pyo3::prelude::*;

pub mod js;
pub mod port;
pub mod pyconv;
pub mod pynum;

#[allow(unused_imports)]
use pynum::Num;

fn error(message: String) -> PyErr {
    use pyo3::exceptions as e;
    let (kind, text) = message.split_once(": ").unwrap_or(("", message.as_str()));
    let text = text.to_string();
    match kind {
        "TypeError" => e::PyTypeError::new_err(text),
        "KeyError" => e::PyKeyError::new_err(text),
        "IndexError" => e::PyIndexError::new_err(text),
        "OverflowError" => e::PyOverflowError::new_err(text),
        "ZeroDivisionError" => e::PyZeroDivisionError::new_err(text),
        "AttributeError" => e::PyAttributeError::new_err(text),
        "RuntimeError" => e::PyRuntimeError::new_err(text),
        "NotImplementedError" => e::PyNotImplementedError::new_err(text),
        "LookupError" => e::PyLookupError::new_err(text),
        "ArithmeticError" => e::PyArithmeticError::new_err(text),
        "UnicodeError" => e::PyUnicodeError::new_err(text),
        "ValueError" => e::PyValueError::new_err(text),
        _ => e::PyValueError::new_err(message),
    }
}

fn create_audio_player_inner(enabled: bool) -> Result<serde_json::Value, String> {
    let out = port::create_audio_player(enabled)?;
    Ok(out)
}

/// `create_audio_player`.
#[pyfunction]
#[pyo3(name = "create_audio_player", signature = (enabled=true))]
fn create_audio_player(py: Python<'_>, enabled: bool) -> PyResult<Py<PyAny>> {
    create_audio_player_inner(enabled)
        .map_err(error)
        .and_then(|v| crate::pyconv::ToPy::to_py(&v, py))
}

fn pacing_for_inner(_mood: Bound<'_, PyAny>) -> Result<serde_json::Value, String> {
    let _mood: serde_json::Value = crate::pyconv::FromPy::from_py(&_mood)?;
    let out = port::pacing_for(_mood)?;
    Ok(out)
}

/// `pacing_for`.
#[pyfunction]
#[pyo3(name = "pacing_for", signature = (_mood))]
fn pacing_for(py: Python<'_>, _mood: Bound<'_, PyAny>) -> PyResult<Py<PyAny>> {
    pacing_for_inner(_mood)
        .map_err(error)
        .and_then(|v| crate::pyconv::ToPy::to_py(&v, py))
}

fn is_provider_available_inner(_provider: Bound<'_, PyAny>) -> Result<bool, String> {
    let _provider: serde_json::Value = crate::pyconv::FromPy::from_py(&_provider)?;
    let out = port::is_provider_available(_provider)?;
    Ok(out)
}

/// `is_provider_available`.
#[pyfunction]
#[pyo3(name = "is_provider_available", signature = (_provider))]
fn is_provider_available(_provider: Bound<'_, PyAny>) -> PyResult<bool> {
    is_provider_available_inner(_provider).map_err(error)
}

fn normalise_percent_inner(value: f64, _fallback: String) -> Result<String, String> {
    let out = port::normalise_percent(value, _fallback)?;
    Ok(out)
}

/// `normalise_percent`.
#[pyfunction]
#[pyo3(name = "normalise_percent", signature = (value, _fallback))]
fn normalise_percent(value: f64, _fallback: String) -> PyResult<String> {
    normalise_percent_inner(value, _fallback).map_err(error)
}

fn normalise_hertz_inner(value: f64, _fallback: String) -> Result<String, String> {
    let out = port::normalise_hertz(value, _fallback)?;
    Ok(out)
}

/// `normalise_hertz`.
#[pyfunction]
#[pyo3(name = "normalise_hertz", signature = (value, _fallback))]
fn normalise_hertz(value: f64, _fallback: String) -> PyResult<String> {
    normalise_hertz_inner(value, _fallback).map_err(error)
}

fn number_in_inner(value: f64, _fallback: i64) -> Result<serde_json::Value, String> {
    let out = port::number_in(value, _fallback)?;
    Ok(out)
}

/// `number_in`.
#[pyfunction]
#[pyo3(name = "number_in", signature = (value, _fallback = 0))]
fn number_in(py: Python<'_>, value: f64, _fallback: i64) -> PyResult<Py<PyAny>> {
    number_in_inner(value, _fallback)
        .map_err(error)
        .and_then(|v| crate::pyconv::ToPy::to_py(&v, py))
}

fn shift_percent_inner(base: String, delta: Bound<'_, PyAny>) -> Result<String, String> {
    let delta: serde_json::Value = crate::pyconv::FromPy::from_py(&delta)?;
    let out = port::shift_percent(base, delta)?;
    Ok(out)
}

/// `shift_percent`.
#[pyfunction]
#[pyo3(name = "shift_percent", signature = (base, delta))]
fn shift_percent(base: String, delta: Bound<'_, PyAny>) -> PyResult<String> {
    shift_percent_inner(base, delta).map_err(error)
}

fn shift_hertz_inner(base: String, delta: Bound<'_, PyAny>) -> Result<String, String> {
    let delta: serde_json::Value = crate::pyconv::FromPy::from_py(&delta)?;
    let out = port::shift_hertz(base, delta)?;
    Ok(out)
}

/// `shift_hertz`.
#[pyfunction]
#[pyo3(name = "shift_hertz", signature = (base, delta))]
fn shift_hertz(base: String, delta: Bound<'_, PyAny>) -> PyResult<String> {
    shift_hertz_inner(base, delta).map_err(error)
}

#[pymodule]
#[pyo3(name = "_native")]
fn native_module(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(create_audio_player, m)?)?;
    m.add_function(wrap_pyfunction!(pacing_for, m)?)?;
    m.add_function(wrap_pyfunction!(is_provider_available, m)?)?;
    m.add_function(wrap_pyfunction!(normalise_percent, m)?)?;
    m.add_function(wrap_pyfunction!(normalise_hertz, m)?)?;
    m.add_function(wrap_pyfunction!(number_in, m)?)?;
    m.add_function(wrap_pyfunction!(shift_percent, m)?)?;
    m.add_function(wrap_pyfunction!(shift_hertz, m)?)?;
    Ok(())
}
