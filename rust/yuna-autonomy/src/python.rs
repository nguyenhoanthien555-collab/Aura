use std::path::PathBuf;

use pyo3::exceptions::{PyRuntimeError, PyValueError};
use pyo3::prelude::*;
use tokio::runtime::{Builder, Runtime};

use crate::outbox::{MAX_LEASE_MS, NotificationOutbox, OutboxError};
use crate::schedule::ProactiveTick;

#[pyclass(frozen, module = "yuna_autonomy_rs._native")]
struct ProactiveLease(ProactiveTick);

#[pyclass(frozen, module = "yuna_autonomy_rs._native")]
struct ProactiveSchedule {
    db: NotificationOutbox,
    runtime: Runtime,
}

#[pymethods]
impl ProactiveSchedule {
    #[new]
    fn new(py: Python<'_>, path: PathBuf, first_due_ms: i64, cadence_ms: i64) -> PyResult<Self> {
        py.detach(move || {
            let runtime = Builder::new_multi_thread()
                .worker_threads(1)
                .thread_name("yuna-proactive-sqlx")
                .enable_all()
                .build()
                .map_err(|error| PyRuntimeError::new_err(error.to_string()))?;
            let db = runtime.block_on(async {
                let db = NotificationOutbox::open(&path).await?;
                db.proactive_schedule()
                    .register("proactive", first_due_ms, cadence_ms)
                    .await?;
                Ok::<_, OutboxError>(db)
            })?;
            Ok(Self { db, runtime })
        })
    }

    fn claim(&self, py: Python<'_>, now_ms: i64) -> PyResult<Option<ProactiveLease>> {
        py.detach(|| {
            self.runtime
                .block_on(self.db.proactive_schedule().claim_due(now_ms, MAX_LEASE_MS))
        })
        .map(|tick| tick.map(ProactiveLease))
        .map_err(Into::into)
    }

    fn complete(&self, py: Python<'_>, lease: &ProactiveLease, now_ms: i64) -> PyResult<bool> {
        py.detach(|| {
            self.runtime.block_on(
                self.db
                    .proactive_schedule()
                    .complete(&lease.0, now_ms, None),
            )
        })
        .map_err(Into::into)
    }

    fn retry(&self, py: Python<'_>, lease: &ProactiveLease, now_ms: i64) -> PyResult<bool> {
        py.detach(|| {
            self.runtime
                .block_on(self.db.proactive_schedule().retry(&lease.0, now_ms))
        })
        .map_err(Into::into)
    }
}

impl From<OutboxError> for PyErr {
    fn from(error: OutboxError) -> Self {
        match error {
            OutboxError::Invalid(_) => PyValueError::new_err(error.to_string()),
            _ => PyRuntimeError::new_err(error.to_string()),
        }
    }
}

#[pymodule]
#[pyo3(name = "_native")]
fn native(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<ProactiveSchedule>()?;
    module.add_class::<ProactiveLease>()
}
