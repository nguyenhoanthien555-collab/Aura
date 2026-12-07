pub mod acp_protocol;
pub mod agy_bridge;
pub mod observability;
pub mod session_manager;
pub mod win_job;

pub use acp_protocol::{
    ACP_PROTOCOL_VERSION, AgentCapabilities, AgentInfo, AuthMethod, ClientCapabilities, ClientInfo,
    ContentBlock, FsCapabilities, IncomingJsonRpc, InitializeParams, InitializeResult,
    JSONRPC_PERMISSION_DENIED_CODE, JSONRPC_VERSION, JsonRpcError, JsonRpcId,
    JsonRpcNotification, JsonRpcRequest, JsonRpcResponse, PromptCapabilities, SessionCancelParams,
    SessionCapabilities, SessionCloseParams, SessionListParams, SessionListResult,
    SessionLoadParams, SessionLoadResult, SessionNewParams, SessionNewResult, SessionPromptParams,
    SessionPromptResult, SessionResumeParams, SessionResumeResult, SessionSetModelParams,
    SessionSummary, SessionUpdate, SessionUpdateNotification, UsageMetrics,
};
pub use agy_bridge::{AcpError, AgyBridge, AgyBridgeConfig, resolve_agy_cli_path};
pub use observability::{AcpMetrics, AcpMetricsSnapshot};
pub use session_manager::{
    AcpSessionRecord, AcpSessionStore, SessionManager, normalize_windows_path,
    paths_match_workspace,
};
