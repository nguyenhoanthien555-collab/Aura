//! Python bindings for `voice/`: generated from the signatures in `port.rs` by rust-anything.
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

fn create_tts_provider_inner(
    name: String,
    options: Option<Bound<'_, PyAny>>,
) -> Result<serde_json::Value, String> {
    let options: Option<serde_json::Value> = match &options {
        None => None,
        Some(v) => Some(crate::pyconv::FromPy::from_py(v)?),
    };
    let out = port::create_tts_provider(name, options)?;
    Ok(out)
}

/// `create_tts_provider`.
#[pyfunction]
#[pyo3(name = "create_tts_provider", signature = (name=String::from("auto"), options=None))]
fn create_tts_provider(
    py: Python<'_>,
    name: String,
    options: Option<Bound<'_, PyAny>>,
) -> PyResult<Py<PyAny>> {
    create_tts_provider_inner(name, options)
        .map_err(error)
        .and_then(|v| crate::pyconv::ToPy::to_py(&v, py))
}

fn create_stt_provider_inner(
    name: String,
    options: Option<Bound<'_, PyAny>>,
) -> Result<serde_json::Value, String> {
    let options: Option<serde_json::Value> = match &options {
        None => None,
        Some(v) => Some(crate::pyconv::FromPy::from_py(v)?),
    };
    let out = port::create_stt_provider(name, options)?;
    Ok(out)
}

/// `create_stt_provider`.
#[pyfunction]
#[pyo3(name = "create_stt_provider", signature = (name=String::from("auto"), options=None))]
fn create_stt_provider(
    py: Python<'_>,
    name: String,
    options: Option<Bound<'_, PyAny>>,
) -> PyResult<Py<PyAny>> {
    create_stt_provider_inner(name, options)
        .map_err(error)
        .and_then(|v| crate::pyconv::ToPy::to_py(&v, py))
}

fn create_microphone_inner(options: Option<Bound<'_, PyAny>>) -> Result<serde_json::Value, String> {
    let options: Option<serde_json::Value> = match &options {
        None => None,
        Some(v) => Some(crate::pyconv::FromPy::from_py(v)?),
    };
    let out = port::create_microphone(options)?;
    Ok(out)
}

/// `create_microphone`.
#[pyfunction]
#[pyo3(name = "create_microphone", signature = (options=None))]
fn create_microphone(py: Python<'_>, options: Option<Bound<'_, PyAny>>) -> PyResult<Py<PyAny>> {
    create_microphone_inner(options)
        .map_err(error)
        .and_then(|v| crate::pyconv::ToPy::to_py(&v, py))
}

#[pymodule]
#[pyo3(name = "_native")]
fn native_module(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(create_tts_provider, m)?)?;
    m.add_function(wrap_pyfunction!(create_stt_provider, m)?)?;
    m.add_function(wrap_pyfunction!(create_microphone, m)?)?;
    Ok(())
}
