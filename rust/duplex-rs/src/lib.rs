//! Python bindings for `voice/duplex/`: generated from the signatures in `port.rs` by rust-anything.

use pyo3::prelude::*;
use pyo3::types::PyBytes;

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

fn compute_energy_and_zcr_inner(pcm_bytes: Bound<'_, PyAny>) -> Result<serde_json::Value, String> {
    let pcm_bytes: serde_json::Value = crate::pyconv::FromPy::from_py(&pcm_bytes)?;
    let out = port::compute_energy_and_zcr(pcm_bytes)?;
    Ok(out)
}

/// `compute_energy_and_zcr`.
#[pyfunction]
#[pyo3(name = "compute_energy_and_zcr", signature = (pcm_bytes))]
fn compute_energy_and_zcr(py: Python<'_>, pcm_bytes: Bound<'_, PyAny>) -> PyResult<Py<PyAny>> {
    compute_energy_and_zcr_inner(pcm_bytes)
        .map_err(error)
        .and_then(|v| crate::pyconv::ToPy::to_py(&v, py))
}

/// Thread-safe AudioRingBuffer exposed to Python via PyO3.
#[pyclass(name = "AudioRingBuffer")]
pub struct PyAudioRingBuffer {
    inner: port::AudioRingBuffer,
}

#[pymethods]
impl PyAudioRingBuffer {
    #[new]
    #[allow(clippy::too_many_arguments)]
    #[pyo3(signature = (capacity_samples=None, default_frame_samples=None, max_buffer_frames=None, sample_rate=None, frame_duration_ms=None, speech_threshold_db=None, zcr_speech_min=None, zcr_speech_max=None, onset_frames=None, hangover_frames=None, noise_adapt_rate=None))]
    fn new(
        capacity_samples: Option<usize>,
        default_frame_samples: Option<usize>,
        max_buffer_frames: Option<usize>,
        sample_rate: Option<u32>,
        frame_duration_ms: Option<usize>,
        speech_threshold_db: Option<f64>,
        zcr_speech_min: Option<f64>,
        zcr_speech_max: Option<f64>,
        onset_frames: Option<usize>,
        hangover_frames: Option<usize>,
        noise_adapt_rate: Option<f64>,
    ) -> Self {
        let sr = sample_rate.unwrap_or(16000);
        let frame_ms = frame_duration_ms.unwrap_or(20);
        let def_frame_samples = default_frame_samples.unwrap_or((sr as usize * frame_ms) / 1000);
        let cap = capacity_samples.unwrap_or_else(|| {
            let max_frames = max_buffer_frames.unwrap_or(500);
            max_frames * def_frame_samples
        });
        let ring = port::AudioRingBuffer::with_vad_config(
            cap,
            def_frame_samples,
            sr,
            speech_threshold_db.unwrap_or(-38.0),
            zcr_speech_min.unwrap_or(0.03),
            zcr_speech_max.unwrap_or(0.65),
            onset_frames.unwrap_or(3),
            hangover_frames.unwrap_or(15),
            noise_adapt_rate.unwrap_or(0.05),
        );
        PyAudioRingBuffer { inner: ring }
    }

    #[pyo3(signature = (pcm_bytes))]
    fn push_bytes(&self, pcm_bytes: &[u8]) -> usize {
        self.inner.push_bytes(pcm_bytes)
    }

    #[pyo3(signature = (pcm_bytes))]
    fn push_frame(&self, pcm_bytes: &[u8]) -> usize {
        self.inner.push_bytes(pcm_bytes)
    }

    #[pyo3(signature = (num_bytes=None))]
    fn pop_frame<'py>(
        &self,
        py: Python<'py>,
        num_bytes: Option<usize>,
    ) -> Option<Bound<'py, PyBytes>> {
        let frame_samples = num_bytes.map(|b| b / 2);
        self.inner
            .pop_frame(frame_samples)
            .map(|b| PyBytes::new(py, &b))
    }

    fn pull_frame<'py>(&self, py: Python<'py>) -> Option<Bound<'py, PyBytes>> {
        self.inner.pop_frame(None).map(|b| PyBytes::new(py, &b))
    }

    #[pyo3(signature = (num_bytes=None))]
    fn peek_frame<'py>(
        &self,
        py: Python<'py>,
        num_bytes: Option<usize>,
    ) -> Option<Bound<'py, PyBytes>> {
        let frame_samples = num_bytes.map(|b| b / 2);
        self.inner
            .peek_frame(frame_samples)
            .map(|b| PyBytes::new(py, &b))
    }

    #[pyo3(signature = (num_bytes=None))]
    fn pop_frame_and_analyze<'py>(
        &self,
        py: Python<'py>,
        num_bytes: Option<usize>,
    ) -> Option<(Bound<'py, PyBytes>, f64, f64)> {
        let frame_samples = num_bytes.map(|b| b / 2);
        self.inner
            .pop_frame_and_analyze(frame_samples)
            .map(|(b, rms, zcr)| (PyBytes::new(py, &b), rms, zcr))
    }

    #[pyo3(signature = (num_bytes=None, timestamp_ms=None))]
    fn process_vad_frame<'py>(
        &self,
        py: Python<'py>,
        num_bytes: Option<usize>,
        timestamp_ms: Option<f64>,
    ) -> Option<(Bound<'py, PyBytes>, f64, f64, bool, String)> {
        let frame_samples = num_bytes.map(|b| b / 2);
        self.inner
            .process_vad_frame(frame_samples, timestamp_ms)
            .map(|(b, rms, zcr, is_speech, state)| {
                (PyBytes::new(py, &b), rms, zcr, is_speech, state)
            })
    }

    #[getter]
    fn buffered_samples(&self) -> usize {
        self.inner.buffered_samples()
    }

    #[getter]
    fn buffered_bytes(&self) -> usize {
        self.inner.buffered_bytes()
    }

    #[getter]
    fn buffered_frames(&self) -> usize {
        self.inner.buffered_frames(None)
    }

    #[pyo3(signature = (frame_samples=None))]
    fn count_buffered_frames(&self, frame_samples: Option<usize>) -> usize {
        self.inner.buffered_frames(frame_samples)
    }

    #[getter]
    fn capacity(&self) -> usize {
        self.inner.capacity()
    }

    #[getter]
    fn is_empty(&self) -> bool {
        self.inner.is_empty()
    }

    #[getter]
    fn sample_rate(&self) -> u32 {
        self.inner.sample_rate()
    }

    #[getter]
    fn vad_state(&self) -> String {
        self.inner.vad_state()
    }

    fn clear(&self) {
        self.inner.clear();
    }

    fn reset_vad(&self) {
        self.inner.reset_vad();
    }
}

#[pymodule]
#[pyo3(name = "_native")]
fn native_module(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(compute_energy_and_zcr, m)?)?;
    m.add_class::<PyAudioRingBuffer>()?;
    Ok(())
}
