//! Python bindings for `memory/semantic.py`: generated from the signatures in `port.rs` by rust-anything.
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

fn cosine_inner(left: Vec<f64>, right: Vec<f64>) -> Result<f64, String> {
    let out = port::cosine(left, right)?;
    Ok(out)
}

/// `cosine`.
#[pyfunction]
#[pyo3(name = "cosine", signature = (left, right))]
fn cosine(left: Vec<f64>, right: Vec<f64>) -> PyResult<f64> {
    cosine_inner(left, right).map_err(error)
}

fn encode_vector_inner(vector: Vec<f64>) -> Result<serde_json::Value, String> {
    let out = port::encode_vector(vector)?;
    Ok(out)
}

/// `encode_vector`.
#[pyfunction]
#[pyo3(name = "encode_vector", signature = (vector))]
fn encode_vector(py: Python<'_>, vector: Vec<f64>) -> PyResult<Py<PyAny>> {
    encode_vector_inner(vector)
        .map_err(error)
        .and_then(|v| crate::pyconv::ToPy::to_py(&v, py))
}

fn decode_vector_inner(blob: Bound<'_, PyAny>) -> Result<Vec<f64>, String> {
    let blob: serde_json::Value = crate::pyconv::FromPy::from_py(&blob)?;
    let out = port::decode_vector(blob)?;
    Ok(out)
}

/// `decode_vector`.
#[pyfunction]
#[pyo3(name = "decode_vector", signature = (blob))]
fn decode_vector(blob: Bound<'_, PyAny>) -> PyResult<Vec<f64>> {
    decode_vector_inner(blob).map_err(error)
}

fn search_knn_inner(query: Vec<f32>, candidates: Vec<Vec<f32>>, k: usize) -> Vec<(usize, f32)> {
    port::search_knn(&query, &candidates, k)
}

/// `search_knn`.
#[pyfunction]
#[pyo3(name = "search_knn", signature = (query, candidates, k))]
fn search_knn(query: Vec<f32>, candidates: Vec<Vec<f32>>, k: usize) -> PyResult<Vec<(usize, f32)>> {
    Ok(search_knn_inner(query, candidates, k))
}

#[pymodule]
#[pyo3(name = "_native")]
fn native_module(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(cosine, m)?)?;
    m.add_function(wrap_pyfunction!(encode_vector, m)?)?;
    m.add_function(wrap_pyfunction!(decode_vector, m)?)?;
    m.add_function(wrap_pyfunction!(search_knn, m)?)?;
    Ok(())
}
