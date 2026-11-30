//! Canonical serialization and SHA-256 for the Python sync contracts.

#![forbid(unsafe_code)]

use pyo3::prelude::*;
use pyo3::types::{PyBool, PyDict, PyInt, PyList, PyString, PyTuple};
use serde_json::Value;

mod port;

// The native serializer covers built-in JSON values with predictable byte
// representations. Python owns float formatting, coercions and errors for
// everything else. The depth cap also routes cyclic objects to Python safely.
fn native_value(value: &Bound<'_, PyAny>, depth: usize) -> Option<Value> {
    if depth == 32 {
        return None;
    }

    if value.is_none() {
        return Some(Value::Null);
    }
    if let Ok(text) = value.cast_exact::<PyString>() {
        return Some(Value::String(text.to_cow().ok()?.into_owned()));
    }
    if let Ok(flag) = value.cast_exact::<PyBool>() {
        return Some(Value::Bool(flag.is_true()));
    }
    if let Ok(number) = value.cast_exact::<PyInt>() {
        return Some(Value::from(number.extract::<i64>().ok()?));
    }
    if let Ok(values) = value.cast_exact::<PyList>() {
        return native_array(values.iter(), depth);
    }
    if let Ok(values) = value.cast_exact::<PyTuple>() {
        return native_array(values.iter(), depth);
    }
    if let Ok(fields) = value.cast_exact::<PyDict>() {
        let mut map = serde_json::Map::new();
        for (key, item) in fields.iter() {
            let key = key.cast_exact::<PyString>().ok()?.to_cow().ok()?;
            map.insert(key.into_owned(), native_value(&item, depth + 1)?);
        }
        return Some(Value::Object(map));
    }
    None
}

fn native_array<'py>(
    items: impl Iterator<Item = Bound<'py, PyAny>>,
    depth: usize,
) -> Option<Value> {
    let items = items
        .map(|item| native_value(&item, depth + 1))
        .collect::<Option<Vec<_>>>()?;
    Some(Value::Array(items))
}

fn python_json<'py>(
    data: &Bound<'py, PyAny>,
    compact: bool,
    ensure_ascii: bool,
) -> PyResult<Bound<'py, PyString>> {
    let py = data.py();
    let options = PyDict::new(py);
    options.set_item("sort_keys", true)?;
    options.set_item("ensure_ascii", ensure_ascii)?;
    options.set_item("default", py.get_type::<PyString>())?;
    if compact {
        options.set_item("separators", (",", ":"))?;
    }
    py.import("json")?
        .call_method("dumps", (data,), Some(&options))?
        .cast_into()
        .map_err(Into::into)
}

fn serialization_error(error: String) -> PyErr {
    pyo3::exceptions::PyValueError::new_err(error)
}

#[pyfunction]
fn canonical_json(data: &Bound<'_, PyAny>) -> PyResult<Py<PyString>> {
    if let Some(value) = native_value(data, 0) {
        let text = port::canonical_json(value).map_err(serialization_error)?;
        return Ok(PyString::new(data.py(), &text).unbind());
    }
    Ok(python_json(data, true, false)?.unbind())
}

#[pyfunction]
#[pyo3(signature = (payload, *, ensure_ascii = false))]
fn compute_payload_hash(payload: &Bound<'_, PyAny>, ensure_ascii: bool) -> PyResult<String> {
    if !ensure_ascii && let Some(value) = native_value(payload, 0) {
        return port::compute_payload_hash(value).map_err(serialization_error);
    }
    let serialized = python_json(payload, true, ensure_ascii)?;
    Ok(port::sha256_hex(&serialized.to_cow()?))
}

#[pyfunction]
fn canonical_request_hash(
    tool: &Bound<'_, PyAny>,
    arguments: &Bound<'_, PyAny>,
) -> PyResult<String> {
    if let Ok(tool) = tool.cast_exact::<PyString>()
        && let (Ok(tool), Some(arguments)) = (tool.to_cow(), native_value(arguments, 1))
    {
        return port::canonical_request_hash(tool.into_owned(), arguments)
            .map_err(serialization_error);
    }
    let request = PyDict::new(tool.py());
    request.set_item("tool", tool)?;
    request.set_item("arguments", arguments)?;
    let serialized = python_json(request.as_any(), false, false)?;
    Ok(port::sha256_hex(&serialized.to_cow()?))
}

#[pymodule]
#[pyo3(name = "_native")]
fn native_module(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(canonical_request_hash, m)?)?;
    m.add_function(wrap_pyfunction!(canonical_json, m)?)?;
    m.add_function(wrap_pyfunction!(compute_payload_hash, m)?)?;
    Ok(())
}
