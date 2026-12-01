use std::collections::BTreeMap;
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use pyo3::exceptions::{PyRuntimeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::PyBytes;

use crate::pcm::pcm16_le;
use crate::playback::PlaybackCancel;
use crate::{mp3, wasapi, wasapi_output, world_playback};
use yuna_world::vmc::VmcExpressions;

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
        .map_err(capture_failure)?;
    Ok(PyBytes::new(py, &data))
}

#[pyfunction]
fn capture_pcm16_on_activity(
    py: Python<'_>,
    seconds: f64,
    threshold: f32,
    callback: Py<PyAny>,
) -> PyResult<Bound<'_, PyBytes>> {
    let duration = Duration::try_from_secs_f64(seconds)
        .map_err(|_| PyValueError::new_err("invalid microphone duration"))?;
    let data = py.detach(|| {
        let mut notified = Ok(());
        let pcm = wasapi::capture_on_activity(duration, threshold, |offset| {
            notified = Python::attach(|attached| callback.call1(attached, (offset,)).map(drop));
        })
        .map_err(capture_failure)?;
        notified?;
        Ok::<_, PyErr>(pcm16_le(&pcm))
    })?;
    Ok(PyBytes::new(py, &data))
}

fn capture_failure(error: wasapi::CaptureError) -> PyErr {
    match error {
        wasapi::CaptureError::InvalidDuration | wasapi::CaptureError::InvalidThreshold => {
            PyValueError::new_err(error.to_string())
        }
        _ => PyRuntimeError::new_err("native microphone capture failed"),
    }
}

#[pyclass(frozen, module = "yuna_voice_rs._native")]
#[derive(Default)]
struct PcmCapture(AtomicBool);

#[pymethods]
impl PcmCapture {
    #[new]
    fn new() -> Self {
        Self::default()
    }

    fn stop(&self) {
        self.0.store(true, Ordering::Release);
    }

    #[pyo3(signature = (seconds, threshold=None, callback=None))]
    fn record<'py>(
        &self,
        py: Python<'py>,
        seconds: f64,
        threshold: Option<f32>,
        callback: Option<Py<PyAny>>,
    ) -> PyResult<Option<Bound<'py, PyBytes>>> {
        let duration = Duration::try_from_secs_f64(seconds)
            .map_err(|_| PyValueError::new_err("invalid microphone duration"))?;
        let data = py.detach(|| {
            let mut notified = Ok(());
            let pcm = wasapi::capture_cancellable(duration, threshold, &self.0, |offset| {
                if let Some(callback) = &callback {
                    notified =
                        Python::attach(|attached| callback.call1(attached, (offset,)).map(drop));
                }
            })
            .map_err(capture_failure)?;
            notified?;
            Ok::<_, PyErr>(pcm.map(|samples| pcm16_le(&samples)))
        })?;
        Ok(data.as_deref().map(|bytes| PyBytes::new(py, bytes)))
    }
}

#[pyfunction]
fn output_available(py: Python<'_>) -> bool {
    py.detach(wasapi_output::output_available)
}

#[pyclass(frozen, module = "yuna_voice_rs._native")]
#[derive(Default)]
struct Mp3Playback(Arc<PlaybackCancel>);

#[pymethods]
impl Mp3Playback {
    #[new]
    fn new() -> Self {
        Self::default()
    }

    fn stop(&self) {
        self.0.stop();
    }

    #[pyo3(signature = (path, timeout, warudo_port=None))]
    fn play(
        &self,
        py: Python<'_>,
        path: PathBuf,
        timeout: f64,
        warudo_port: Option<u16>,
    ) -> PyResult<bool> {
        if warudo_port == Some(0) {
            return Err(PyValueError::new_err("invalid Warudo receiver port"));
        }
        let timeout = Duration::try_from_secs_f64(timeout)
            .ok()
            .and_then(|value| Instant::now().checked_add(value))
            .ok_or_else(|| PyValueError::new_err("invalid playback timeout"))?;
        let cancel = Arc::clone(&self.0);
        py.detach(move || {
            let decoded = mp3::decode(&path, timeout, &cancel)
                .map_err(|error| PyRuntimeError::new_err(error.to_string()))?;
            let Some((rate, pcm)) = decoded else {
                return Ok(false);
            };
            world_playback::play(pcm, rate, cancel, timeout, warudo_port)
                .map(|outcome| outcome == wasapi_output::PlaybackOutcome::Finished)
                .map_err(|error| PyRuntimeError::new_err(error.to_string()))
        })
    }
}

#[pyclass(frozen, module = "yuna_voice_rs._native")]
struct VmcExpressionOutput(Mutex<VmcExpressions>);

#[pymethods]
impl VmcExpressionOutput {
    #[new]
    fn new(port: u16, mapping: BTreeMap<String, String>) -> PyResult<Self> {
        VmcExpressions::connect(port, mapping)
            .map(|output| Self(Mutex::new(output)))
            .map_err(|error| PyValueError::new_err(error.to_string()))
    }

    fn frame(&self, py: Python<'_>, revision: u64, expression: &str) -> PyResult<()> {
        py.detach(|| {
            let mut output = self.0.lock().map_err(|_| vmc_error())?;
            output
                .submit(revision, Some(expression), 1.0)
                .map_err(|_| vmc_error())?;
            output.tick(Instant::now()).map_err(|_| vmc_error())?;
            Ok(())
        })
    }

    fn clear(&self, py: Python<'_>) -> PyResult<()> {
        py.detach(|| {
            let mut output = self.0.lock().map_err(|_| vmc_error())?;
            if !output.clear().map_err(|_| vmc_error())? {
                return Err(vmc_error());
            }
            Ok(())
        })
    }
}

fn vmc_error() -> PyErr {
    PyRuntimeError::new_err("local VMC output unavailable")
}

#[pymodule]
#[pyo3(name = "_native")]
fn native(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(input_available, module)?)?;
    module.add_function(wrap_pyfunction!(capture_pcm16, module)?)?;
    module.add_function(wrap_pyfunction!(capture_pcm16_on_activity, module)?)?;
    module.add_function(wrap_pyfunction!(output_available, module)?)?;
    module.add_class::<PcmCapture>()?;
    module.add_class::<Mp3Playback>()?;
    module.add_class::<VmcExpressionOutput>()
}
