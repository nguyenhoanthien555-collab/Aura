use std::sync::Arc;

use axum::{
    Json,
    extract::{Path, Query, State},
    http::{HeaderMap, StatusCode, header},
    response::{IntoResponse, Response},
};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use yuna_acp::{AcpError, AcpMetricsSnapshot};
use yuna_agent::{
    executor::ApprovalGrant,
    tool_router::{ActionIntent, AuditDecision},
};
use yuna_memory::manager::MemoryManagerError;
use yuna_voice::voice_engine::VoiceEngineState;
use yuna_world::game_engine::osu_state::{OsuGameplayState, OsuWindowState, Win32OsuWindowReader};

use crate::{
    Transport,
    local_inference::{LocalLlmError, LocalLlmState, LocalLlmStatus},
    osu_service::{
        GoLiveRequest, OsuActivateRequest, OsuAutoPickRequest, OsuCalibrateRequest,
        OsuDownloadRequest, OsuEnqueueOutcome, OsuLibraryScanRequest, OsuLoadBeatmapRequest,
        OsuOpenInGameRequest, OsuPlayMode, OsuPlayRequest, OsuQueueRequestBody, OsuSessionService,
        OsuSimulateRequest, StopLiveRequest, StreamProfile,
    },
    stage_window::StageLaunchRequest,
    unauthorized,
};

#[derive(Serialize)]
struct AcpStatusResponse {
    enabled: bool,
    #[serde(flatten)]
    metrics: AcpMetricsSnapshot,
}

pub(crate) async fn get_acp_status(
    State(state): State<Transport>,
    headers: HeaderMap,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    match &state.acp_provider {
        Some(acp) => Json(AcpStatusResponse {
            enabled: true,
            metrics: acp.metrics_snapshot(),
        })
        .into_response(),
        None => Json(AcpStatusResponse {
            enabled: false,
            metrics: AcpMetricsSnapshot::default(),
        })
        .into_response(),
    }
}

pub(crate) async fn list_acp_sessions(
    State(state): State<Transport>,
    headers: HeaderMap,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let Some(acp) = &state.acp_provider else {
        return acp_disabled_response();
    };
    match acp.list_sessions().await {
        Ok(sessions) => Json(json!({ "enabled": true, "sessions": sessions })).into_response(),
        Err(err) => acp_error_response(err),
    }
}

#[derive(Deserialize, Default)]
pub(crate) struct AcpResumeRequest {
    session_id: Option<String>,
}

pub(crate) async fn resume_acp_session(
    State(state): State<Transport>,
    headers: HeaderMap,
    payload: Option<Json<AcpResumeRequest>>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let Some(acp) = &state.acp_provider else {
        return acp_disabled_response();
    };
    let req = payload.map(|Json(v)| v).unwrap_or_default();
    match acp.resume_session(req.session_id.as_deref()).await {
        Ok(session_id) => Json(json!({ "ok": true, "session_id": session_id })).into_response(),
        Err(err) => acp_error_response(err),
    }
}

pub(crate) async fn reset_acp_session(
    State(state): State<Transport>,
    headers: HeaderMap,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let Some(acp) = &state.acp_provider else {
        return acp_disabled_response();
    };
    match acp.reset_session().await {
        Ok(session_id) => Json(json!({ "ok": true, "session_id": session_id })).into_response(),
        Err(err) => acp_error_response(err),
    }
}

#[derive(Deserialize)]
pub(crate) struct AcpSetModelRequest {
    model_id: String,
}

pub(crate) async fn set_acp_model(
    State(state): State<Transport>,
    headers: HeaderMap,
    Json(body): Json<AcpSetModelRequest>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let Some(acp) = &state.acp_provider else {
        return acp_disabled_response();
    };
    match acp.set_model(&body.model_id).await {
        Ok(()) => Json(json!({ "ok": true, "model_id": body.model_id.trim() })).into_response(),
        Err(err) => acp_error_response(err),
    }
}

pub(crate) async fn cancel_acp_turn(
    State(state): State<Transport>,
    headers: HeaderMap,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let Some(acp) = &state.acp_provider else {
        return acp_disabled_response();
    };
    match acp.cancel_active_turn().await {
        Ok(()) => Json(json!({ "ok": true })).into_response(),
        Err(err) => acp_error_response(err),
    }
}

pub(crate) async fn get_hybrid_memory_stats(
    State(state): State<Transport>,
    headers: HeaderMap,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let Some(cm) = &state.conversation_manager else {
        return (
            StatusCode::SERVICE_UNAVAILABLE,
            Json(json!({ "available": false, "error": "memory manager not attached" })),
        )
            .into_response();
    };
    match cm.memory().stats().await {
        Ok(stats) => Json(json!({ "available": true, "stats": stats })).into_response(),
        Err(err) => memory_error_response(err),
    }
}

#[derive(Deserialize)]
pub(crate) struct MemorySummaryRequest {
    session_id: Option<String>,
    summary: String,
    turn_range: Option<String>,
}

pub(crate) async fn save_memory_summary(
    State(state): State<Transport>,
    headers: HeaderMap,
    Json(body): Json<MemorySummaryRequest>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let Some(cm) = &state.conversation_manager else {
        return (
            StatusCode::SERVICE_UNAVAILABLE,
            Json(json!({ "ok": false, "error": "memory manager not attached" })),
        )
            .into_response();
    };
    let sid = body
        .session_id
        .as_deref()
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .unwrap_or("default");
    let range = body.turn_range.as_deref().unwrap_or("");
    match cm
        .memory()
        .save_session_summary(sid, &body.summary, range)
        .await
    {
        Ok(saved) => Json(json!({ "ok": true, "summary": saved })).into_response(),
        Err(err) => memory_error_response(err),
    }
}

#[derive(Deserialize)]
pub(crate) struct RouteToolRequest {
    action_type: String,
    #[serde(default)]
    args: Value,
    #[serde(default)]
    autonomous: bool,
    approval_id: Option<String>,
    approval_fingerprint: Option<String>,
}

pub(crate) async fn route_tool_intent(
    State(state): State<Transport>,
    headers: HeaderMap,
    Json(body): Json<RouteToolRequest>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let Some(cm) = &state.conversation_manager else {
        return conversation_unavailable_response();
    };

    let args = if body.args.is_null() {
        json!({})
    } else {
        body.args
    };
    let intent = ActionIntent {
        action_type: body.action_type,
        args,
    };
    let approval = match (body.approval_id, body.approval_fingerprint) {
        (Some(id), Some(fp)) if !id.trim().is_empty() && !fp.trim().is_empty() => {
            Some(ApprovalGrant {
                approval_id: id,
                fingerprint: fp,
            })
        }
        _ => None,
    };

    let outcome = cm
        .route_and_execute_intent(&intent, approval.as_ref(), body.autonomous)
        .await;
    let status = match outcome.routed.decision {
        AuditDecision::Allowed => StatusCode::OK,
        AuditDecision::ConfirmationRequired | AuditDecision::Denied => StatusCode::FORBIDDEN,
    };
    (status, Json(outcome)).into_response()
}

pub(crate) async fn get_tool_audit(
    State(state): State<Transport>,
    headers: HeaderMap,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let Some(cm) = &state.conversation_manager else {
        return Json(json!({ "entries": [] })).into_response();
    };
    let entries = cm.tool_router().audit_entries();
    Json(json!({ "entries": entries })).into_response()
}

#[derive(Deserialize, Default)]
pub(crate) struct WarudoExpressionRequest {
    preset: Option<String>,
    expression: Option<String>,
    intensity: Option<f32>,
    animation: Option<String>,
    #[serde(default)]
    reset: bool,
}

pub(crate) async fn set_warudo_expression(
    State(state): State<Transport>,
    headers: HeaderMap,
    Json(body): Json<WarudoExpressionRequest>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let Some(cm) = &state.conversation_manager else {
        return conversation_unavailable_response();
    };

    let intent = if body.reset {
        ActionIntent {
            action_type: "warudo.reset".to_owned(),
            args: json!({}),
        }
    } else if let Some(anim) = body.animation.filter(|a| !a.trim().is_empty()) {
        ActionIntent {
            action_type: "warudo.animation".to_owned(),
            args: json!({ "name": anim }),
        }
    } else {
        let preset = body
            .preset
            .or(body.expression)
            .unwrap_or_else(|| "neutral".to_owned());
        let intensity = body.intensity.unwrap_or(0.75);
        ActionIntent {
            action_type: "warudo.expression".to_owned(),
            args: json!({ "preset": preset, "intensity": intensity }),
        }
    };

    let outcome = cm.route_and_execute_intent(&intent, None, false).await;
    if outcome.routed.decision != AuditDecision::Allowed {
        return (
            StatusCode::FORBIDDEN,
            Json(json!({ "ok": false, "outcome": outcome })),
        )
            .into_response();
    }
    if !outcome.executed {
        return (
            StatusCode::BAD_REQUEST,
            Json(json!({ "ok": false, "error": outcome.detail })),
        )
            .into_response();
    }
    Json(json!({ "ok": true, "snapshot": outcome.detail })).into_response()
}

pub(crate) async fn get_warudo_status(
    State(state): State<Transport>,
    headers: HeaderMap,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let Some(cm) = &state.conversation_manager else {
        return conversation_unavailable_response();
    };
    let snap = cm.warudo().lock().await.snapshot();
    Json(snap).into_response()
}

#[derive(Deserialize)]
#[serde(untagged)]
pub(crate) enum OsuEventPayload {
    Wrapped {
        state: OsuGameplayState,
        now_ms: Option<u64>,
    },
    Direct(OsuGameplayState),
}

pub(crate) async fn post_osu_event(
    State(state): State<Transport>,
    headers: HeaderMap,
    Json(payload): Json<OsuEventPayload>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let Some(cm) = &state.conversation_manager else {
        return conversation_unavailable_response();
    };
    let summary = match payload {
        OsuEventPayload::Wrapped { state: osu, now_ms } => match now_ms {
            Some(ts) => cm.ingest_osu_state_at(&osu, ts).await,
            None => cm.ingest_osu_state(&osu).await,
        },
        OsuEventPayload::Direct(osu) => cm.ingest_osu_state(&osu).await,
    };
    Json(json!({ "ok": true, "summary": summary })).into_response()
}

pub(crate) async fn get_osu_status(
    State(state): State<Transport>,
    headers: HeaderMap,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let live_window = Win32OsuWindowReader::new().query_window();
    let mut status = if let Some(cm) = &state.conversation_manager {
        cm.osu_status_json().await
    } else {
        json!({
            "armed": false,
            "kill_switch": false,
            "bound_window": null,
        })
    };
    let service_snapshot = state.osu_service.status_snapshot().await;
    if let Some(obj) = status.as_object_mut() {
        obj.insert(
            "live_window".to_owned(),
            serde_json::to_value(live_window).unwrap_or(Value::Null),
        );
        if let Some(svc_obj) = service_snapshot.as_object() {
            for (k, v) in svc_obj {
                obj.insert(k.clone(), v.clone());
            }
        }
    }
    Json(status).into_response()
}

#[derive(Deserialize, Default)]
pub(crate) struct OsuArmRequest {
    #[serde(default)]
    armed: bool,
    window: Option<OsuWindowState>,
    guest_offline_confirmed: Option<bool>,
    approval_id: Option<String>,
    approval_fingerprint: Option<String>,
}

pub(crate) async fn arm_osu_controller(
    State(state): State<Transport>,
    headers: HeaderMap,
    Json(body): Json<OsuArmRequest>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    if let Some(confirmed) = body.guest_offline_confirmed {
        state.osu_service.set_guest_offline_confirmed(confirmed).await;
    }
    let Some(cm) = &state.conversation_manager else {
        return conversation_unavailable_response();
    };

    if !body.armed {
        let mut ctrl = cm.osu_controller().lock().await;
        let _ = ctrl.disarm();
        state.osu_service.mark_armed_live(false).await;
        return Json(json!({ "ok": true, "armed": false })).into_response();
    }

    let intent = ActionIntent {
        action_type: "osu.arm".to_owned(),
        args: json!({ "armed": true }),
    };
    let approval = match (body.approval_id, body.approval_fingerprint) {
        (Some(id), Some(fp)) if !id.trim().is_empty() && !fp.trim().is_empty() => {
            Some(ApprovalGrant {
                approval_id: id,
                fingerprint: fp,
            })
        }
        _ => None,
    };
    let routed = cm
        .tool_router()
        .evaluate_intent(&intent, approval.as_ref(), false);
    if routed.decision != AuditDecision::Allowed {
        return (
            StatusCode::FORBIDDEN,
            Json(json!({
                "ok": false,
                "armed": false,
                "decision": routed.decision,
                "code": routed.code,
                "reason": routed.reason,
                "fingerprint": routed.fingerprint,
            })),
        )
            .into_response();
    }

    let window = body
        .window
        .unwrap_or_else(|| Win32OsuWindowReader::new().query_window());
    let mut ctrl = cm.osu_controller().lock().await;
    match ctrl.arm(&window) {
        Ok(()) => {
            state.osu_service.mark_armed_live(ctrl.is_armed()).await;
            Json(json!({
                "ok": true,
                "armed": ctrl.is_armed(),
                "bound_window": ctrl.guard().bound_window,
            }))
            .into_response()
        }
        Err(err) => (
            StatusCode::UNPROCESSABLE_ENTITY,
            Json(json!({
                "ok": false,
                "armed": false,
                "error": err.to_string(),
            })),
        )
            .into_response(),
    }
}

pub(crate) async fn post_osu_load_beatmap(
    State(state): State<Transport>,
    headers: HeaderMap,
    Json(body): Json<OsuLoadBeatmapRequest>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }

    let result = if body.source.as_deref().is_some_and(|s| s.eq_ignore_ascii_case("demo")) {
        state.osu_service.load_demo_beatmap().await
    } else if let Some(content) = body.content.as_deref() {
        state
            .osu_service
            .load_beatmap_content(content, body.label)
            .await
    } else if let Some(path) = body.path.as_deref() {
        state.osu_service.load_beatmap_path(path).await
    } else {
        state.osu_service.load_demo_beatmap().await
    };

    match result {
        Ok(beatmap) => Json(json!({ "ok": true, "beatmap": beatmap })).into_response(),
        Err(err) => (
            StatusCode::UNPROCESSABLE_ENTITY,
            Json(json!({ "ok": false, "error": err })),
        )
            .into_response(),
    }
}

pub(crate) async fn post_osu_simulate(
    State(state): State<Transport>,
    headers: HeaderMap,
    body: Option<Json<OsuSimulateRequest>>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let req = body.map(|b| b.0).unwrap_or_default();
    match state.osu_service.run_headless_simulation(&req).await {
        Ok(report) => {
            if req.record_to_memory.unwrap_or(false)
                && let Some(cm) = &state.conversation_manager
            {
                let summary = format!(
                    "osu! headless simulation on \"{} - {} [{}]\": acc {:.1}%, max combo {}x, misses {}",
                    report.beatmap.artist,
                    report.beatmap.title,
                    report.beatmap.version,
                    report.accuracy_pct,
                    report.max_combo,
                    report.misses
                );
                let _ = cm
                    .memory()
                    .remember_episode(&summary, &["osu", "headless_test"], 0.5)
                    .await;
            }
            Json(json!({ "ok": true, "report": report })).into_response()
        }
        Err(err) => (
            StatusCode::UNPROCESSABLE_ENTITY,
            Json(json!({ "ok": false, "error": err })),
        )
            .into_response(),
    }
}

pub(crate) async fn post_osu_stop(
    State(state): State<Transport>,
    headers: HeaderMap,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    if let Some(cm) = &state.conversation_manager {
        let mut ctrl = cm.osu_controller().lock().await;
        let _ = ctrl.disarm();
    }
    state.osu_service.stop().await;
    Json(json!({
        "ok": true,
        "armed": false,
        "mode": "stopped",
    }))
    .into_response()
}

pub(crate) async fn post_osu_soft_stop(
    State(state): State<Transport>,
    headers: HeaderMap,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    if let Some(cm) = &state.conversation_manager {
        let mut ctrl = cm.osu_controller().lock().await;
        let _ = ctrl.disarm();
    }
    let mind_snap = state.mind.snapshot().await;
    let mut payload = state.osu_service.soft_stop_for_outro(&mind_snap.mood).await;
    let spoken = payload["outro_spoken_vi"].as_str().unwrap_or("").to_owned();
    let prompt = payload["outro_prompt"].as_str().unwrap_or("").to_owned();
    OsuSessionService::broadcast_outro_to_mind(&state.mind, &spoken, &prompt).await;
    if !spoken.is_empty() {
        state
            .osu_service
            .speak_via_director(&spoken, "osu_soft_stop")
            .await;
    }
    let kill_active = state.mind.kill_switch().is_triggered();
    if let Some(obj) = payload.as_object_mut() {
        obj.insert("kill_switch_active".to_owned(), json!(kill_active));
        obj.insert("tts_and_agy_alive".to_owned(), json!(!kill_active));
    }
    Json(payload).into_response()
}

#[derive(Deserialize)]
pub(crate) struct TikTokConnectRequest {
    username: String,
}

pub(crate) async fn get_tiktok_bridge_status(
    State(state): State<Transport>,
    headers: HeaderMap,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let st = state.osu_service.tiktok_bridge_status().await;
    Json(st).into_response()
}

pub(crate) async fn post_tiktok_bridge_connect(
    State(state): State<Transport>,
    headers: HeaderMap,
    Json(body): Json<TikTokConnectRequest>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let port = resolve_transport_port(&headers);
    let transport_url = format!("http://127.0.0.1:{port}");
    match state
        .osu_service
        .connect_tiktok_bridge(&body.username, &transport_url, state.auth_token())
        .await
    {
        Ok(st) => Json(json!({
            "ok": true,
            "running": st.running,
            "username": st.username,
            "script_available": st.script_available,
        }))
        .into_response(),
        Err(err) => (
            StatusCode::UNPROCESSABLE_ENTITY,
            Json(json!({
                "ok": false,
                "running": false,
                "error": err,
            })),
        )
            .into_response(),
    }
}

pub(crate) async fn post_tiktok_bridge_disconnect(
    State(state): State<Transport>,
    headers: HeaderMap,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let st = state.osu_service.disconnect_tiktok_bridge().await;
    Json(json!({
        "ok": true,
        "running": st.running,
        "username": st.username,
        "script_available": st.script_available,
    }))
    .into_response()
}

fn resolve_transport_port(headers: &HeaderMap) -> u16 {
    if let Some(host_val) = headers.get(header::HOST).and_then(|v| v.to_str().ok())
        && let Some((_, port_str)) = host_val.rsplit_once(':')
        && let Ok(parsed) = port_str.trim().parse::<u16>()
        && parsed > 0
    {
        return parsed;
    }
    std::env::var("YUNA_TRANSPORT_PORT")
        .ok()
        .and_then(|v| v.trim().parse::<u16>().ok())
        .filter(|p| *p > 0)
        .unwrap_or(8012)
}

#[derive(Deserialize, Default)]
pub(crate) struct OsuSearchQuery {
    #[serde(default)]
    q: String,
    online: Option<bool>,
    limit: Option<usize>,
    live_only: Option<bool>,
}

pub(crate) async fn get_osu_song_search(
    State(state): State<Transport>,
    headers: HeaderMap,
    Query(query): Query<OsuSearchQuery>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let include_online = query.online.unwrap_or(false);
    let limit = query.limit.unwrap_or(12).clamp(1, 30);
    let exclude_builtins = query.live_only.unwrap_or(false);
    let results = state
        .osu_service
        .search_songs_filtered(&query.q, include_online, limit, exclude_builtins)
        .await;
    Json(json!({
        "ok": true,
        "query": query.q,
        "include_online": include_online,
        "live_only": exclude_builtins,
        "results": results,
    }))
    .into_response()
}

pub(crate) async fn post_osu_library_scan(
    State(state): State<Transport>,
    headers: HeaderMap,
    body: Option<Json<OsuLibraryScanRequest>>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let dir = body.and_then(|b| b.0.dir);
    match state.osu_service.scan_library(dir.as_deref()).await {
        Ok(outcome) => Json(json!({
            "ok": true,
            "indexed_total": outcome.indexed_total,
            "newly_added": outcome.newly_added,
            "scanned_dirs": outcome.scanned_dirs,
        }))
        .into_response(),
        Err(err) => (
            StatusCode::UNPROCESSABLE_ENTITY,
            Json(json!({ "ok": false, "error": err })),
        )
            .into_response(),
    }
}

pub(crate) async fn get_osu_queue(
    State(state): State<Transport>,
    headers: HeaderMap,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    Json(state.osu_service.queue_snapshot().await).into_response()
}

pub(crate) async fn post_osu_queue_request(
    State(state): State<Transport>,
    headers: HeaderMap,
    Json(body): Json<OsuQueueRequestBody>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let requester = body.requester.as_deref().unwrap_or("host");
    let from_chat = body.from_chat.unwrap_or(false);
    let include_online = body.include_online.unwrap_or(false);
    let force_accept = body.force_accept.unwrap_or(false);
    let mind_snap = state.mind.snapshot().await;
    let mood_snap = crate::mind_routes::mood_snapshot_from_mind(&mind_snap);
    match state
        .osu_service
        .enqueue_request(
            requester,
            &body.query,
            from_chat,
            include_online,
            &mood_snap,
            force_accept,
        )
        .await
    {
        Ok(OsuEnqueueOutcome::Enqueued { item, decision }) => Json(json!({
            "ok": true,
            "declined": false,
            "item": item,
            "decision": decision,
        }))
        .into_response(),
        Ok(OsuEnqueueOutcome::Declined {
            query,
            matched,
            decision,
        }) => Json(json!({
            "ok": true,
            "declined": true,
            "query": query,
            "matched": matched,
            "item": null,
            "decision": decision,
        }))
        .into_response(),
        Ok(OsuEnqueueOutcome::Ignored) => {
            Json(json!({ "ok": true, "ignored": true, "declined": false, "item": null }))
                .into_response()
        }
        Err(err) => (
            StatusCode::UNPROCESSABLE_ENTITY,
            Json(json!({ "ok": false, "error": err })),
        )
            .into_response(),
    }
}

pub(crate) async fn post_osu_auto_pick(
    State(state): State<Transport>,
    headers: HeaderMap,
    body: Option<Json<OsuAutoPickRequest>>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let req = body.map(|b| b.0).unwrap_or_default();
    let live_mood = if req
        .mood_hint
        .as_deref()
        .map(str::trim)
        .is_some_and(|s| !s.is_empty())
    {
        req.mood_hint.clone()
    } else {
        Some(state.mind.snapshot().await.mood)
    };
    match state
        .osu_service
        .auto_pick_song(live_mood.as_deref(), req.requester.as_deref())
        .await
    {
        Ok(item) => Json(json!({ "ok": true, "item": item })).into_response(),
        Err(err) => (
            StatusCode::UNPROCESSABLE_ENTITY,
            Json(json!({ "ok": false, "error": err })),
        )
            .into_response(),
    }
}

pub(crate) async fn post_osu_queue_approve(
    State(state): State<Transport>,
    headers: HeaderMap,
    Path(id): Path<String>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    match state.osu_service.approve_queue_item(&id).await {
        Some(item) => Json(json!({ "ok": true, "id": id, "item": item })).into_response(),
        None => (
            StatusCode::NOT_FOUND,
            Json(json!({ "ok": false, "id": id, "error": "queue item not pending review or not found" })),
        )
            .into_response(),
    }
}

pub(crate) async fn post_osu_queue_skip(
    State(state): State<Transport>,
    headers: HeaderMap,
    Path(id): Path<String>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let skipped = state.osu_service.skip_queue_item(&id).await;
    Json(json!({ "ok": skipped, "id": id })).into_response()
}

pub(crate) async fn delete_osu_queue_item(
    State(state): State<Transport>,
    headers: HeaderMap,
    Path(id): Path<String>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let removed = state.osu_service.remove_queue_item(&id).await;
    Json(json!({ "ok": removed, "id": id })).into_response()
}

pub(crate) async fn post_osu_activate(
    State(state): State<Transport>,
    headers: HeaderMap,
    Json(body): Json<OsuActivateRequest>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    match state
        .osu_service
        .activate_with_mind(&body, Some(Arc::clone(&state.mind)))
        .await
    {
        Ok(status) => Json(json!({ "ok": true, "status": status })).into_response(),
        Err(err) => (
            StatusCode::UNPROCESSABLE_ENTITY,
            Json(json!({ "ok": false, "error": err })),
        )
            .into_response(),
    }
}

pub(crate) async fn post_osu_play(
    State(state): State<Transport>,
    headers: HeaderMap,
    body: Option<Json<OsuPlayRequest>>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let mut req = body.map(|b| b.0).unwrap_or_default();
    if req.mood.is_none() || req.social_energy.is_none() {
        let mind_snap = state.mind.snapshot().await;
        if req.mood.is_none() {
            req.mood = Some(mind_snap.mood);
        }
        if req.social_energy.is_none() {
            req.social_energy = Some(mind_snap.affect.drives.social_energy as f32);
        }
    }
    // Non-blocking background execution for Live Play so Studio UI stays instant & responsive
    // across 2-6 minute songs (while Headless Play stays synchronous for deterministic reports/tests).
    if req.mode == Some(OsuPlayMode::Live) && req.background.unwrap_or(true) {
        return match state
            .osu_service
            .start_live_play_background(req, Some(Arc::clone(&state.mind)))
            .await
        {
            Ok(started) => (StatusCode::ACCEPTED, Json(started)).into_response(),
            Err(err) => (
                StatusCode::UNPROCESSABLE_ENTITY,
                Json(json!({ "ok": false, "error": err })),
            )
                .into_response(),
        };
    }

    match state
        .osu_service
        .play_song_with_mind(&req, Some(Arc::clone(&state.mind)))
        .await
    {
        Ok(outcome) => {
            if req.record_to_memory.unwrap_or(false)
                && let Some(cm) = &state.conversation_manager
            {
                let summary = format!(
                    "Yuna played osu! song \"{}\": acc {:.1}%, max combo {}x, misses {}",
                    outcome.played_entry.display_name(),
                    outcome.report.accuracy_pct,
                    outcome.report.max_combo,
                    outcome.report.misses
                );
                let _ = cm
                    .memory()
                    .remember_episode(&summary, &["osu", "song_play"], 0.5)
                    .await;
            }
            Json(json!({
                "ok": true,
                "played_entry": outcome.played_entry,
                "request_id": outcome.request_id,
                "report": outcome.report,
            }))
            .into_response()
        }
        Err(err) => (
            StatusCode::UNPROCESSABLE_ENTITY,
            Json(json!({ "ok": false, "error": err })),
        )
            .into_response(),
    }
}

pub(crate) async fn post_osu_download_beatmap(
    State(state): State<Transport>,
    headers: HeaderMap,
    Json(body): Json<OsuDownloadRequest>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    match state.osu_service.download_beatmap(&body).await {
        Ok(outcome) => Json(json!({
            "ok": true,
            "beatmapset_id": outcome.beatmapset_id,
            "osz_path": outcome.osz_path,
            "extract_dir": outcome.extract_dir,
            "extracted_maps": outcome.extracted_maps,
            "in_game_import": outcome.in_game_import,
        }))
        .into_response(),
        Err(err) => (
            StatusCode::UNPROCESSABLE_ENTITY,
            Json(json!({ "ok": false, "error": err })),
        )
            .into_response(),
    }
}

pub(crate) async fn post_osu_open_in_game(
    State(state): State<Transport>,
    headers: HeaderMap,
    Json(body): Json<OsuOpenInGameRequest>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    match state.osu_service.open_in_game(&body).await {
        Ok(import_status) => Json(json!({
            "ok": true,
            "in_game_import": import_status,
        }))
        .into_response(),
        Err(err) => (
            StatusCode::UNPROCESSABLE_ENTITY,
            Json(json!({ "ok": false, "error": err })),
        )
            .into_response(),
    }
}

pub(crate) async fn post_voice_barge_in(
    State(state): State<Transport>,
    headers: HeaderMap,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    state.mind.stop_avatar_speech();
    if let Some(cm) = &state.conversation_manager {
        let outcome = cm.trigger_barge_in().await;
        return Json(outcome).into_response();
    }

    let cancelled_acp = if let Some(acp) = &state.acp_provider {
        if acp.active_session_id().await.is_some() {
            acp.cancel_active_turn().await.is_ok()
        } else {
            false
        }
    } else {
        false
    };

    Json(json!({
        "ok": true,
        "cancelled_acp": cancelled_acp,
        "voice_state": VoiceEngineState::Listening,
        "generation": 1,
    }))
    .into_response()
}

pub(crate) async fn get_voice_engine_status(
    State(state): State<Transport>,
    headers: HeaderMap,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let Some(cm) = &state.conversation_manager else {
        return Json(json!({
            "available": false,
            "state": VoiceEngineState::Idle,
            "generation": 1,
            "active_turn_id": null,
        }))
        .into_response();
    };

    let engine = cm.voice_engine().lock().await;
    Json(json!({
        "available": true,
        "state": engine.state(),
        "generation": engine.generation(),
        "active_turn_id": engine.active_turn_id(),
        "last_mood_hint": engine.last_mood_hint(),
        "last_transcript": engine.last_transcript().map(|(s, t)| json!({ "speaker": s, "text": t })),
    }))
    .into_response()
}

pub(crate) async fn get_local_llm_status(
    State(state): State<Transport>,
    headers: HeaderMap,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    match &state.local_llm {
        Some(llm) => Json(llm.status()).into_response(),
        None => Json(LocalLlmStatus {
            state: LocalLlmState::Unloaded,
            active_inferences: 0,
            idle_timeout_secs: crate::local_inference::DEFAULT_LOCAL_LLM_IDLE_TIMEOUT_SECS,
            loaded_at_ms: None,
            last_used_at_ms: None,
            vram_released_verified: false,
            last_error: None,
            free_ram_mb: 0,
            free_vram_mb: None,
        })
        .into_response(),
    }
}

pub(crate) async fn post_local_llm_load(
    State(state): State<Transport>,
    headers: HeaderMap,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let Some(llm) = &state.local_llm else {
        return (
            StatusCode::SERVICE_UNAVAILABLE,
            Json(json!({ "ok": false, "error": "on-demand local LLM controller not attached" })),
        )
            .into_response();
    };
    match llm.ensure_loaded().await {
        Ok(()) => Json(json!({ "ok": true, "status": llm.status() })).into_response(),
        Err(err) => {
            let code = match err {
                LocalLlmError::Budget(_) => StatusCode::UNPROCESSABLE_ENTITY,
                _ => StatusCode::SERVICE_UNAVAILABLE,
            };
            (
                code,
                Json(json!({ "ok": false, "error": err.to_string(), "status": llm.status() })),
            )
                .into_response()
        }
    }
}

pub(crate) async fn post_local_llm_unload(
    State(state): State<Transport>,
    headers: HeaderMap,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let Some(llm) = &state.local_llm else {
        return (
            StatusCode::SERVICE_UNAVAILABLE,
            Json(json!({ "ok": false, "error": "on-demand local LLM controller not attached" })),
        )
            .into_response();
    };
    match llm.force_unload().await {
        Ok(unloaded) => {
            Json(json!({ "ok": true, "unloaded": unloaded, "status": llm.status() }))
                .into_response()
        }
        Err(LocalLlmError::ActiveInferences(active)) => (
            StatusCode::CONFLICT,
            Json(json!({
                "ok": false,
                "unloaded": false,
                "active_inferences": active,
                "status": llm.status(),
            })),
        )
            .into_response(),
        Err(err) => (
            StatusCode::INTERNAL_SERVER_ERROR,
            Json(json!({ "ok": false, "error": err.to_string(), "status": llm.status() })),
        )
            .into_response(),
    }
}

pub(crate) async fn get_stage_status(
    State(state): State<Transport>,
    headers: HeaderMap,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    Json(state.stage_window().status()).into_response()
}

pub(crate) async fn post_stage_launch(
    State(state): State<Transport>,
    headers: HeaderMap,
    payload: Option<Json<StageLaunchRequest>>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let req = payload.map(|Json(v)| v).unwrap_or_default();
    match state.stage_window().launch(&req) {
        Ok(status) => Json(status).into_response(),
        Err(err) => (
            StatusCode::SERVICE_UNAVAILABLE,
            Json(json!({ "ok": false, "running": false, "error": err })),
        )
            .into_response(),
    }
}

pub(crate) async fn post_stage_close(
    State(state): State<Transport>,
    headers: HeaderMap,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    Json(state.stage_window().close()).into_response()
}

pub(crate) async fn get_osu_preflight(
    State(state): State<Transport>,
    headers: HeaderMap,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let report = state.osu_service.preflight_report().await;
    Json(json!({ "ok": true, "preflight": report })).into_response()
}

pub(crate) async fn post_osu_preflight_fix(
    State(state): State<Transport>,
    headers: HeaderMap,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    match state.osu_service.apply_preflight_fix().await {
        Ok(fix) => {
            let preflight = state.osu_service.preflight_report().await;
            Json(json!({
                "ok": true,
                "fix": fix,
                "preflight": preflight,
            }))
            .into_response()
        }
        Err(err) => (
            StatusCode::UNPROCESSABLE_ENTITY,
            Json(json!({ "ok": false, "error": err })),
        )
            .into_response(),
    }
}

pub(crate) async fn get_osu_calibrate(
    State(state): State<Transport>,
    headers: HeaderMap,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let calibration = state.osu_service.calibration_config().await;
    Json(json!({ "ok": true, "calibration": calibration })).into_response()
}

pub(crate) async fn post_osu_calibrate(
    State(state): State<Transport>,
    headers: HeaderMap,
    body: Option<Json<OsuCalibrateRequest>>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let req = body.map(|b| b.0).unwrap_or_default();
    match state.osu_service.update_calibration_and_probe(&req).await {
        Ok((calibration, probe)) => Json(json!({
            "ok": true,
            "calibration": calibration,
            "probe": probe,
        }))
        .into_response(),
        Err(err) => (
            StatusCode::UNPROCESSABLE_ENTITY,
            Json(json!({ "ok": false, "error": err })),
        )
            .into_response(),
    }
}

pub(crate) async fn get_stream_live_status(
    State(state): State<Transport>,
    headers: HeaderMap,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let snapshot = state
        .osu_service
        .live_status_snapshot(&state.mind, state.stage_window())
        .await;
    Json(snapshot).into_response()
}

pub(crate) async fn post_stream_go_live(
    State(state): State<Transport>,
    headers: HeaderMap,
    body: Option<Json<GoLiveRequest>>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let req = body.map(|b| b.0).unwrap_or_default();
    let port = resolve_transport_port(&headers);
    let transport_url = format!("http://127.0.0.1:{port}");
    match state
        .osu_service
        .go_live(
            &req,
            Arc::clone(&state.mind),
            state.stage_window(),
            &transport_url,
            state.auth_token(),
        )
        .await
    {
        Ok(result) => Json(result).into_response(),
        Err(err) => (
            StatusCode::UNPROCESSABLE_ENTITY,
            Json(json!({ "ok": false, "is_live": false, "error": err })),
        )
            .into_response(),
    }
}

pub(crate) async fn post_stream_stop_live(
    State(state): State<Transport>,
    headers: HeaderMap,
    body: Option<Json<StopLiveRequest>>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    if let Some(cm) = &state.conversation_manager {
        let mut ctrl = cm.osu_controller().lock().await;
        let _ = ctrl.disarm();
    }
    let req = body.map(|b| b.0).unwrap_or_default();
    let result = state
        .osu_service
        .stop_live(&req, &state.mind, state.stage_window())
        .await;
    Json(result).into_response()
}

pub(crate) async fn get_stream_profile(
    State(state): State<Transport>,
    headers: HeaderMap,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let profile = state.osu_service.get_stream_profile().await;
    Json(json!({ "ok": true, "profile": profile })).into_response()
}

pub(crate) async fn put_stream_profile(
    State(state): State<Transport>,
    headers: HeaderMap,
    Json(body): Json<StreamProfile>,
) -> Response {
    if let Err(reason) = state.authenticate(&headers, None) {
        return unauthorized(reason);
    }
    let saved = state.osu_service.save_stream_profile(body).await;
    Json(json!({ "ok": true, "profile": saved })).into_response()
}

fn acp_disabled_response() -> Response {
    (
        StatusCode::SERVICE_UNAVAILABLE,
        Json(json!({ "enabled": false, "error": "ACP provider is not enabled" })),
    )
        .into_response()
}

fn conversation_unavailable_response() -> Response {
    (
        StatusCode::SERVICE_UNAVAILABLE,
        Json(json!({ "ok": false, "error": "conversation manager not attached" })),
    )
        .into_response()
}

fn acp_error_response(err: AcpError) -> Response {
    let status = match err {
        AcpError::InvalidConfig(_) | AcpError::WorkspaceMismatch(_) => StatusCode::BAD_REQUEST,
        AcpError::Timeout(_) => StatusCode::GATEWAY_TIMEOUT,
        _ => StatusCode::SERVICE_UNAVAILABLE,
    };
    (
        status,
        Json(json!({ "ok": false, "error": err.to_string() })),
    )
        .into_response()
}

fn memory_error_response(err: MemoryManagerError) -> Response {
    let status = match err {
        MemoryManagerError::SecretRejected(_) | MemoryManagerError::InvalidInput(_) => {
            StatusCode::UNPROCESSABLE_ENTITY
        }
        _ => StatusCode::INTERNAL_SERVER_ERROR,
    };
    (
        status,
        Json(json!({ "ok": false, "error": err.to_string() })),
    )
        .into_response()
}
