use std::path::PathBuf;
use std::sync::Mutex;

use pyo3::exceptions::{PyRuntimeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::PyDict;
use tokio::runtime::{Builder, Runtime};

use crate::arbiter::{
    ArbiterDecision, AttentionArbiter, Impulse, ImpulsePriority, PushOutcome, SuppressionWindow,
};
use crate::outbox::{
    ClaimedNotification, MAX_LEASE_MS, Notification, NotificationOutbox, OutboxError,
};
use crate::schedule::{ProactiveTick, ScheduledSend};
use crate::simulated::{GOAL_STEPS, RoutineError, SimulatedRoutine};

#[pyclass(frozen, module = "yuna_autonomy_rs._native")]
struct ProactiveLease(ProactiveTick);

#[pyclass(frozen, module = "yuna_autonomy_rs._native")]
struct ProactiveSchedule {
    db: NotificationOutbox,
    runtime: Runtime,
}

#[derive(FromPyObject)]
#[pyo3(from_item_all)]
struct SendFields {
    sent_at: String,
    category: String,
    message: String,
    reason: String,
    priority: String,
    ttl_ms: i64,
}

fn local_runtime(thread_name: &str) -> PyResult<Runtime> {
    Builder::new_multi_thread()
        .worker_threads(1)
        .thread_name(thread_name)
        .enable_all()
        .build()
        .map_err(|error| PyRuntimeError::new_err(error.to_string()))
}

#[pymethods]
impl ProactiveSchedule {
    #[new]
    fn new(py: Python<'_>, path: PathBuf, first_due_ms: i64, cadence_ms: i64) -> PyResult<Self> {
        py.detach(move || {
            let runtime = local_runtime("yuna-proactive-sqlx")?;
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

    fn complete_send(
        &self,
        py: Python<'_>,
        lease: &ProactiveLease,
        now_ms: i64,
        fields: SendFields,
    ) -> PyResult<bool> {
        Ok(py.detach(|| {
            self.runtime
                .block_on(self.db.proactive_schedule().complete_send(
                    &lease.0,
                    now_ms,
                    ScheduledSend {
                        sent_at: &fields.sent_at,
                        category: &fields.category,
                        notice: Notification {
                            idempotency_key: "",
                            device_id: "",
                            message: &fields.message,
                            reason: &fields.reason,
                            priority: &fields.priority,
                            source: "proactive",
                            confidence: 1.0,
                            created_at: now_ms,
                            expires_at: now_ms.saturating_add(fields.ttl_ms),
                        },
                    },
                ))
        })?)
    }

    fn recent_sends(&self, py: Python<'_>) -> PyResult<Vec<(String, String, String)>> {
        Ok(py.detach(|| {
            self.runtime
                .block_on(self.db.proactive_schedule().recent_sends("proactive"))
        })?)
    }
}

#[pyclass(frozen, module = "yuna_autonomy_rs._native")]
struct DurableNotifications {
    db: NotificationOutbox,
    runtime: Runtime,
}

#[derive(FromPyObject)]
#[pyo3(from_item_all)]
struct NotificationFields {
    notification_id: String,
    device_id: String,
    message: String,
    reason: String,
    priority: String,
    source: String,
    confidence: f64,
    created_at_ms: i64,
    expires_at_ms: i64,
}

#[pymethods]
impl DurableNotifications {
    #[new]
    fn new(py: Python<'_>, path: PathBuf) -> PyResult<Self> {
        py.detach(move || {
            let runtime = local_runtime("yuna-notifications-sqlx")?;
            let db = runtime.block_on(NotificationOutbox::open(&path))?;
            Ok(Self { db, runtime })
        })
    }

    fn enqueue(&self, py: Python<'_>, fields: NotificationFields) -> PyResult<String> {
        Ok(py.detach(|| {
            self.runtime.block_on(self.db.enqueue(Notification {
                idempotency_key: &fields.notification_id,
                device_id: &fields.device_id,
                message: &fields.message,
                reason: &fields.reason,
                priority: &fields.priority,
                source: &fields.source,
                confidence: fields.confidence,
                created_at: fields.created_at_ms,
                expires_at: fields.expires_at_ms,
            }))
        })?)
    }

    fn claim<'py>(
        &self,
        py: Python<'py>,
        device_id: &str,
        now: i64,
        lease_ms: i64,
        limit: u32,
    ) -> PyResult<Vec<Bound<'py, PyDict>>> {
        let rows = py.detach(|| {
            self.runtime
                .block_on(self.db.claim(device_id, now, lease_ms, limit))
        })?;
        rows.into_iter().map(|row| to_dict(py, row, true)).collect()
    }

    fn collect_legacy<'py>(
        &self,
        py: Python<'py>,
        device_id: &str,
        now: i64,
        limit: u32,
    ) -> PyResult<Vec<Bound<'py, PyDict>>> {
        let rows = py.detach(|| {
            self.runtime
                .block_on(self.db.collect_legacy(device_id, now, limit))
        })?;
        rows.into_iter()
            .map(|row| to_dict(py, row, false))
            .collect()
    }

    fn acknowledge(
        &self,
        py: Python<'_>,
        device_id: &str,
        id: &str,
        lease: &str,
        now: i64,
    ) -> PyResult<bool> {
        Ok(py.detach(|| {
            self.runtime
                .block_on(self.db.acknowledge(device_id, id, lease, now))
        })?)
    }

    fn prune_expired(&self, py: Python<'_>, now: i64) -> PyResult<u64> {
        Ok(py.detach(|| self.runtime.block_on(self.db.prune_expired(now)))?)
    }
}

fn to_dict<'py>(
    py: Python<'py>,
    row: ClaimedNotification,
    leased: bool,
) -> PyResult<Bound<'py, PyDict>> {
    let record = PyDict::new(py);
    record.set_item("notification_id", row.id)?;
    record.set_item("created_at", row.created_at as f64 / 1000.0)?;
    record.set_item("message", row.message)?;
    record.set_item("reason", row.reason)?;
    record.set_item("priority", row.priority)?;
    record.set_item("source", row.source)?;
    record.set_item("confidence", row.confidence)?;
    if leased {
        record.set_item("lease_token", row.lease_token)?;
    }
    Ok(record)
}

impl From<OutboxError> for PyErr {
    fn from(error: OutboxError) -> Self {
        match error {
            OutboxError::Invalid(_) => PyValueError::new_err(error.to_string()),
            _ => PyRuntimeError::new_err(error.to_string()),
        }
    }
}

#[pyclass(frozen, module = "yuna_autonomy_rs._native")]
struct SimulatedPersonalState {
    db: SimulatedRoutine,
    runtime: Runtime,
}

type RoutineSnapshot = (i32, i32, Vec<(i32, i32, i32)>);

#[pymethods]
impl SimulatedPersonalState {
    #[new]
    fn new(py: Python<'_>, path: PathBuf) -> PyResult<Self> {
        py.detach(move || {
            let runtime = local_runtime("yuna-simulated-routine-sqlx")?;
            let db = runtime.block_on(SimulatedRoutine::open(&path))?;
            Ok(Self { db, runtime })
        })
    }

    fn advance(&self, py: Python<'_>, day: i32, phase: i32) -> PyResult<bool> {
        Ok(py.detach(|| self.runtime.block_on(self.db.advance(day, phase)))?)
    }

    fn snapshot(&self, py: Python<'_>) -> PyResult<RoutineSnapshot> {
        let (steps, days) = py.detach(|| self.runtime.block_on(self.db.snapshot()))?;
        Ok((
            steps,
            GOAL_STEPS,
            days.into_iter()
                .map(|row| (row.day, row.phase, row.goal_step))
                .collect(),
        ))
    }
}

impl From<RoutineError> for PyErr {
    fn from(error: RoutineError) -> Self {
        match error {
            RoutineError::InvalidDayOrPhase => PyValueError::new_err(error.to_string()),
            _ => PyRuntimeError::new_err(error.to_string()),
        }
    }
}

#[pyclass(frozen, name = "AttentionArbiter", module = "yuna_autonomy_rs._native")]
struct PyAttentionArbiter {
    inner: Mutex<AttentionArbiter>,
}

#[pymethods]
impl PyAttentionArbiter {
    #[new]
    #[pyo3(signature = (queue_capacity=128, global_cooldown_ms=120_000, max_per_day=0))]
    fn new(queue_capacity: usize, global_cooldown_ms: i64, max_per_day: u32) -> Self {
        let window = SuppressionWindow {
            global_cooldown_ms,
            max_per_day,
            ..SuppressionWindow::default()
        };
        Self {
            inner: Mutex::new(AttentionArbiter::new(queue_capacity, window)),
        }
    }

    #[pyo3(signature = (in_focus_mode=false, in_voice_call=false, quiet_hours=None, utc_offset_minutes=420))]
    fn set_suppression(
        &self,
        in_focus_mode: bool,
        in_voice_call: bool,
        quiet_hours: Option<Vec<(u8, u8)>>,
        utc_offset_minutes: i32,
    ) -> PyResult<()> {
        let mut guard = self
            .inner
            .lock()
            .map_err(|_| PyRuntimeError::new_err("arbiter lock poisoned"))?;
        guard.window.in_focus_mode = in_focus_mode;
        guard.window.in_voice_call = in_voice_call;
        if let Some(windows) = quiet_hours {
            guard.window.quiet_hours = windows;
        }
        guard.window.utc_offset_minutes = utc_offset_minutes;
        Ok(())
    }

    fn set_category_cooldown(&self, kind: &str, cooldown_ms: i64) -> PyResult<()> {
        let mut guard = self
            .inner
            .lock()
            .map_err(|_| PyRuntimeError::new_err("arbiter lock poisoned"))?;
        guard
            .window
            .category_cooldowns_ms
            .insert(kind.to_owned(), cooldown_ms);
        Ok(())
    }

    #[pyo3(signature = (kind, source, priority, summary, created_at_ms, id=None, expires_at_ms=None, dedup_key=None))]
    #[allow(clippy::too_many_arguments)]
    fn push(
        &self,
        kind: &str,
        source: &str,
        priority: &str,
        summary: &str,
        created_at_ms: i64,
        id: Option<&str>,
        expires_at_ms: Option<i64>,
        dedup_key: Option<&str>,
    ) -> PyResult<&'static str> {
        let parsed_priority = ImpulsePriority::parse(priority).ok_or_else(|| {
            PyValueError::new_err(format!("invalid impulse priority: {priority}"))
        })?;
        let mut impulse = Impulse::new(kind, source, parsed_priority, summary, created_at_ms);
        if let Some(explicit_id) = id {
            impulse = impulse.with_id(explicit_id);
        }
        if let Some(exp) = expires_at_ms {
            impulse = impulse.with_expires_at(exp);
        }
        if let Some(key) = dedup_key {
            impulse = impulse.with_dedup_key(key);
        }

        let mut guard = self
            .inner
            .lock()
            .map_err(|_| PyRuntimeError::new_err("arbiter lock poisoned"))?;
        let outcome = match guard.submit(impulse) {
            PushOutcome::Queued => "queued",
            PushOutcome::Deduplicated => "deduplicated",
            PushOutcome::ReplacedLowerPriority => "replaced_lower_priority",
            PushOutcome::DroppedQueueFull => "dropped_queue_full",
        };
        Ok(outcome)
    }

    fn evaluate_next<'py>(&self, py: Python<'py>, now_ms: i64) -> PyResult<Bound<'py, PyDict>> {
        let decision = {
            let mut guard = self
                .inner
                .lock()
                .map_err(|_| PyRuntimeError::new_err("arbiter lock poisoned"))?;
            guard.evaluate_next(now_ms)
        };
        let out = PyDict::new(py);
        match decision {
            ArbiterDecision::Dispatch { impulse, reason } => {
                out.set_item("decision", "dispatch")?;
                out.set_item("reason", reason)?;
                let item = PyDict::new(py);
                item.set_item("id", impulse.id)?;
                item.set_item("kind", impulse.kind)?;
                item.set_item("source", impulse.source)?;
                item.set_item("priority", impulse.priority.as_str())?;
                item.set_item("summary", impulse.summary)?;
                item.set_item("created_at_ms", impulse.created_at_ms)?;
                item.set_item("expires_at_ms", impulse.expires_at_ms)?;
                item.set_item("dedup_key", impulse.dedup_key)?;
                out.set_item("impulse", item)?;
            }
            ArbiterDecision::Suppress {
                impulse_id,
                kind,
                priority,
                reason,
            } => {
                out.set_item("decision", "suppress")?;
                out.set_item("reason", reason)?;
                out.set_item("impulse_id", impulse_id)?;
                out.set_item("kind", kind)?;
                out.set_item("priority", priority.as_str())?;
            }
            ArbiterDecision::Empty { reason } => {
                out.set_item("decision", "empty")?;
                out.set_item("reason", reason)?;
            }
        }
        Ok(out)
    }

    fn queue_len(&self) -> PyResult<usize> {
        let guard = self
            .inner
            .lock()
            .map_err(|_| PyRuntimeError::new_err("arbiter lock poisoned"))?;
        Ok(guard.queue.len())
    }

    fn clear(&self) -> PyResult<()> {
        let mut guard = self
            .inner
            .lock()
            .map_err(|_| PyRuntimeError::new_err("arbiter lock poisoned"))?;
        guard.queue.clear();
        Ok(())
    }
}

#[pymodule]
#[pyo3(name = "_native")]
fn native(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<ProactiveSchedule>()?;
    module.add_class::<DurableNotifications>()?;
    module.add_class::<SimulatedPersonalState>()?;
    module.add_class::<ProactiveLease>()?;
    module.add_class::<PyAttentionArbiter>()
}
