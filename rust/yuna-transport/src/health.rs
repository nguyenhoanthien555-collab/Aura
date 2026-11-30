use std::{sync::Arc, time::Duration};

use axum::{
    Json,
    extract::State,
    http::{HeaderMap, StatusCode},
    response::{IntoResponse, Response},
};
use serde_json::json;
use tokio::time::timeout;

use crate::{Provider, Transport, unauthorized};

const PROBE_TIMEOUT: Duration = Duration::from_secs(2);

pub(crate) async fn liveness(State(state): State<Transport>, headers: HeaderMap) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let primary = state.provider.identity().id;
    let chain = state.fallback.as_ref().map_or_else(
        || primary.to_owned(),
        |fallback| format!("{primary}->{}", fallback.identity().id),
    );
    let vision = state.provider.supports_vision()
        || state
            .fallback
            .as_ref()
            .is_some_and(|fallback| fallback.supports_vision());
    Json(json!({
        "status": "healthy",
        "version": env!("CARGO_PKG_VERSION"),
        "uptime_seconds": state.started.elapsed().as_secs_f64(),
        "runtime": {
            "llm_provider": chain,
            "memory": if state.legacy_transcript.is_some() { "connected" } else { "unavailable" },
            "vision": if vision { "enabled" } else { "disabled" },
            "voice_output": "disabled",
            "voice_input": "disabled",
            "screen": "disabled",
            "companion": "disabled",
            "proactive": "disabled",
            "tools": "disabled",
            "plugins": "disabled"
        }
    }))
    .into_response()
}

async fn is_ready(provider: Option<&Arc<dyn Provider>>) -> bool {
    match provider {
        Some(provider) => timeout(PROBE_TIMEOUT, provider.readiness())
            .await
            .unwrap_or(false),
        None => false,
    }
}

pub(crate) async fn readiness(State(state): State<Transport>) -> Response {
    let Ok(_permit) = state.probe_slots.try_acquire() else {
        return unavailable("readiness probe is busy");
    };
    let (primary, fallback) = tokio::select! {
        biased;
        _ = state.shutdown.cancelled() => return unavailable("runtime is stopping"),
        status = async {
            tokio::join!(is_ready(Some(&state.provider)), is_ready(state.fallback.as_ref()))
        } => status,
    };
    let provider = if primary {
        &state.provider
    } else if fallback {
        state
            .fallback
            .as_ref()
            .expect("only configured providers can be ready")
    } else {
        return unavailable("language model provider unavailable");
    };
    Json(json!({"ready": true, "llm_provider": provider.identity().id, "problems": []}))
        .into_response()
}

fn unavailable(problem: &'static str) -> Response {
    (
        StatusCode::SERVICE_UNAVAILABLE,
        Json(json!({"ready": false, "llm_provider": "unknown", "problems": [problem]})),
    )
        .into_response()
}
