use axum::{
    Json,
    extract::{Path, State},
    http::{HeaderMap, StatusCode},
    response::{IntoResponse, Response},
};
use serde::Deserialize;
use serde_json::{Value, json};
use yuna_agent::{executor::ToolStatus, runtime::StepInput};

use crate::{Transport, unauthorized};

#[derive(Deserialize)]
pub(crate) struct ExecuteToolRequest {
    tool: String,
    #[serde(default)]
    arguments: Value,
}

#[derive(Deserialize)]
pub(crate) struct CreateTaskRequest {
    #[serde(default = "default_session")]
    session_id: String,
    goal: String,
    steps: Vec<StepInput>,
    #[serde(default = "default_auto_run")]
    auto_run: bool,
}

fn default_session() -> String {
    "default".into()
}

fn default_auto_run() -> bool {
    true
}

#[derive(Deserialize)]
pub(crate) struct ApproveStepRequest {
    step_id: String,
    approval_id: String,
    fingerprint: String,
}

pub(crate) async fn list_tools(State(state): State<Transport>, headers: HeaderMap) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let Some(agent) = &state.agent else {
        return agent_disabled();
    };
    let tools = agent.executor().allowed_specs();
    Json(json!({
        "enabled": agent.executor().policy().enabled,
        "count": tools.len(),
        "tools": tools,
    }))
    .into_response()
}

pub(crate) async fn execute_tool(
    State(state): State<Transport>,
    headers: HeaderMap,
    Json(payload): Json<ExecuteToolRequest>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let Some(agent) = &state.agent else {
        return agent_disabled();
    };
    let args = if payload.arguments.is_null() {
        json!({})
    } else {
        payload.arguments
    };
    let result = agent.executor().execute(&payload.tool, args, None).await;
    let status = match result.status {
        ToolStatus::Succeeded => StatusCode::OK,
        ToolStatus::ConfirmationRequired => StatusCode::ACCEPTED,
        ToolStatus::Denied => StatusCode::FORBIDDEN,
        ToolStatus::TimedOut => StatusCode::GATEWAY_TIMEOUT,
        ToolStatus::Failed | ToolStatus::Unverified => StatusCode::UNPROCESSABLE_ENTITY,
    };
    (status, Json(result)).into_response()
}

pub(crate) async fn create_task(
    State(state): State<Transport>,
    headers: HeaderMap,
    Json(payload): Json<CreateTaskRequest>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let Some(agent) = &state.agent else {
        return agent_disabled();
    };
    let created = match agent
        .create_task(&payload.session_id, &payload.goal, payload.steps)
        .await
    {
        Ok(task) => task,
        Err(msg) => {
            return (
                StatusCode::UNPROCESSABLE_ENTITY,
                Json(json!({"detail": {"error": "invalid_task", "message": msg}})),
            )
                .into_response();
        }
    };
    if !payload.auto_run {
        return (StatusCode::CREATED, Json(created)).into_response();
    }
    match agent.run_task(&created.task_id).await {
        Ok(task) => (StatusCode::OK, Json(task)).into_response(),
        Err(msg) => (
            StatusCode::INTERNAL_SERVER_ERROR,
            Json(json!({"detail": {"error": "task_run_failed", "message": msg}})),
        )
            .into_response(),
    }
}

pub(crate) async fn get_task(
    State(state): State<Transport>,
    headers: HeaderMap,
    Path(task_id): Path<String>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let Some(agent) = &state.agent else {
        return agent_disabled();
    };
    match agent.get_task(&task_id).await {
        Ok(task) => Json(task).into_response(),
        Err(_) => (
            StatusCode::NOT_FOUND,
            Json(json!({"detail": {"error": "task_not_found"}})),
        )
            .into_response(),
    }
}

pub(crate) async fn approve_task_step(
    State(state): State<Transport>,
    headers: HeaderMap,
    Path(task_id): Path<String>,
    Json(payload): Json<ApproveStepRequest>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let Some(agent) = &state.agent else {
        return agent_disabled();
    };
    match agent
        .approve_and_resume(
            &task_id,
            &payload.step_id,
            &payload.approval_id,
            &payload.fingerprint,
        )
        .await
    {
        Ok(task) => Json(task).into_response(),
        Err(msg) => (
            StatusCode::CONFLICT,
            Json(json!({"detail": {"error": "approval_rejected", "message": msg}})),
        )
            .into_response(),
    }
}

pub(crate) async fn cancel_task(
    State(state): State<Transport>,
    headers: HeaderMap,
    Path(task_id): Path<String>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let Some(agent) = &state.agent else {
        return agent_disabled();
    };
    match agent.cancel_task(&task_id).await {
        Ok(task) => Json(task).into_response(),
        Err(msg) => (
            StatusCode::NOT_FOUND,
            Json(json!({"detail": {"error": "cancel_failed", "message": msg}})),
        )
            .into_response(),
    }
}

fn agent_disabled() -> Response {
    (
        StatusCode::NOT_IMPLEMENTED,
        Json(json!({"detail": {"error": "agent_disabled", "message": "Native Rust Agent is not enabled."}})),
    )
        .into_response()
}
