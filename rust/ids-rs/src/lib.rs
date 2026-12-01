//! Python bindings for `core/ids.py`: generated from the signatures in `port.rs` by rust-anything.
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

fn new_id_inner(prefix: String) -> Result<String, String> {
    let out = port::new_id(prefix)?;
    Ok(out)
}

/// `new_id`.
#[pyfunction]
#[pyo3(name = "new_id", signature = (prefix))]
fn new_id(prefix: String) -> PyResult<String> {
    new_id_inner(prefix).map_err(error)
}

fn new_task_id_inner() -> Result<String, String> {
    let out = port::new_task_id()?;
    Ok(out)
}

/// `new_task_id`.
#[pyfunction]
#[pyo3(name = "new_task_id", signature = ())]
fn new_task_id() -> PyResult<String> {
    new_task_id_inner().map_err(error)
}

fn new_run_id_inner() -> Result<String, String> {
    let out = port::new_run_id()?;
    Ok(out)
}

/// `new_run_id`.
#[pyfunction]
#[pyo3(name = "new_run_id", signature = ())]
fn new_run_id() -> PyResult<String> {
    new_run_id_inner().map_err(error)
}

fn new_tool_call_id_inner() -> Result<String, String> {
    let out = port::new_tool_call_id()?;
    Ok(out)
}

/// `new_tool_call_id`.
#[pyfunction]
#[pyo3(name = "new_tool_call_id", signature = ())]
fn new_tool_call_id() -> PyResult<String> {
    new_tool_call_id_inner().map_err(error)
}

fn new_observation_id_inner() -> Result<String, String> {
    let out = port::new_observation_id()?;
    Ok(out)
}

/// `new_observation_id`.
#[pyfunction]
#[pyo3(name = "new_observation_id", signature = ())]
fn new_observation_id() -> PyResult<String> {
    new_observation_id_inner().map_err(error)
}

fn new_step_id_inner() -> Result<String, String> {
    let out = port::new_step_id()?;
    Ok(out)
}

/// `new_step_id`.
#[pyfunction]
#[pyo3(name = "new_step_id", signature = ())]
fn new_step_id() -> PyResult<String> {
    new_step_id_inner().map_err(error)
}

fn new_gap_id_inner() -> Result<String, String> {
    let out = port::new_gap_id()?;
    Ok(out)
}

/// `new_gap_id`.
#[pyfunction]
#[pyo3(name = "new_gap_id", signature = ())]
fn new_gap_id() -> PyResult<String> {
    new_gap_id_inner().map_err(error)
}

fn new_session_id_inner() -> Result<String, String> {
    let out = port::new_session_id()?;
    Ok(out)
}

/// `new_session_id`.
#[pyfunction]
#[pyo3(name = "new_session_id", signature = ())]
fn new_session_id() -> PyResult<String> {
    new_session_id_inner().map_err(error)
}

fn new_confirmation_id_inner() -> Result<String, String> {
    let out = port::new_confirmation_id()?;
    Ok(out)
}

/// `new_confirmation_id`.
#[pyfunction]
#[pyo3(name = "new_confirmation_id", signature = ())]
fn new_confirmation_id() -> PyResult<String> {
    new_confirmation_id_inner().map_err(error)
}

fn new_clarification_id_inner() -> Result<String, String> {
    let out = port::new_clarification_id()?;
    Ok(out)
}

/// `new_clarification_id`.
#[pyfunction]
#[pyo3(name = "new_clarification_id", signature = ())]
fn new_clarification_id() -> PyResult<String> {
    new_clarification_id_inner().map_err(error)
}

fn is_valid_id_inner(value: Bound<'_, PyAny>) -> Result<bool, String> {
    if let Ok(s) = value.extract::<String>()
        && let Some((prefix, hex)) = s.split_once('_')
        && !prefix.is_empty()
        && prefix.chars().all(|c| c.is_ascii_lowercase())
        && hex.len() == 16
        && hex
            .chars()
            .all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase())
    {
        return Ok(true);
    }
    Ok(false)
}

/// `is_valid_id`.
#[pyfunction]
#[pyo3(name = "is_valid_id", signature = (value))]
fn is_valid_id(value: Bound<'_, PyAny>) -> PyResult<bool> {
    is_valid_id_inner(value).map_err(error)
}

#[pymodule]
#[pyo3(name = "_native")]
fn native_module(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(new_id, m)?)?;
    m.add_function(wrap_pyfunction!(new_task_id, m)?)?;
    m.add_function(wrap_pyfunction!(new_run_id, m)?)?;
    m.add_function(wrap_pyfunction!(new_tool_call_id, m)?)?;
    m.add_function(wrap_pyfunction!(new_observation_id, m)?)?;
    m.add_function(wrap_pyfunction!(new_step_id, m)?)?;
    m.add_function(wrap_pyfunction!(new_gap_id, m)?)?;
    m.add_function(wrap_pyfunction!(new_session_id, m)?)?;
    m.add_function(wrap_pyfunction!(new_confirmation_id, m)?)?;
    m.add_function(wrap_pyfunction!(new_clarification_id, m)?)?;
    m.add_function(wrap_pyfunction!(is_valid_id, m)?)?;
    Ok(())
}
