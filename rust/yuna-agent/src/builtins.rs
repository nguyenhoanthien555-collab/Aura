use std::{
    path::{Component, Path, PathBuf},
    sync::Arc,
    time::{SystemTime, UNIX_EPOCH},
};

use serde_json::{Value, json};
use yuna_memory::{
    core_blocks::{CoreMemoryError, CoreMemoryStore},
    episodes::EpisodeScope,
    hybrid::HybridReader,
};

use crate::{
    executor::{Evidence, EvidenceKind, ToolExecError, ToolFuture, ToolHandler, ToolOutput, ToolRegistry, ToolSpec},
    policy::{SideEffect, ToolRisk},
};

const MAX_READ_BYTES: usize = 16 * 1024;
const MAX_WRITE_BYTES: usize = 16 * 1024;

pub fn register_default_tools(
    registry: &mut ToolRegistry,
    workspace_root: Option<PathBuf>,
    memory_reader: Option<Arc<HybridReader>>,
) {
    registry.register(Arc::new(SystemInformationTool));
    if let Some(root) = workspace_root {
        registry.register(Arc::new(WorkspaceListDirTool { root: root.clone() }));
        registry.register(Arc::new(WorkspaceReadFileTool { root: root.clone() }));
        registry.register(Arc::new(WorkspaceWriteNoteTool { root }));
    }
    if let Some(reader) = memory_reader {
        registry.register(Arc::new(MemorySearchTool { reader }));
    }
}

/// Register Letta-style Core Memory tools (`memory_read_blocks` and `memory_edit_block`).
pub fn register_core_memory_tools(registry: &mut ToolRegistry, core_store: Arc<CoreMemoryStore>) {
    registry.register(Arc::new(MemoryReadBlocksTool {
        store: core_store.clone(),
    }));
    registry.register(Arc::new(MemoryEditBlockTool { store: core_store }));
}

struct SystemInformationTool;

impl ToolHandler for SystemInformationTool {
    fn spec(&self) -> ToolSpec {
        ToolSpec {
            name: "system_information".into(),
            description: "Return basic host OS, architecture, and logical CPU count.".into(),
            risk: ToolRisk::Safe,
            side_effect: SideEffect::ReadOnly,
            idempotent: true,
            verification_required: false,
        }
    }

    fn execute(&self, _args: Value) -> ToolFuture {
        Box::pin(async move {
            let cpus = std::thread::available_parallelism()
                .map(|n| n.get())
                .unwrap_or(1);
            let info = json!({
                "os": std::env::consts::OS,
                "arch": std::env::consts::ARCH,
                "family": std::env::consts::FAMILY,
                "logical_cpus": cpus,
            });
            Ok(ToolOutput {
                value: info,
                evidence: vec![Evidence {
                    kind: EvidenceKind::Observation,
                    verified: true,
                    summary: "Observed host runtime constants".into(),
                }],
            })
        })
    }
}

struct MemorySearchTool {
    reader: Arc<HybridReader>,
}

impl ToolHandler for MemorySearchTool {
    fn spec(&self) -> ToolSpec {
        ToolSpec {
            name: "memory_search".into(),
            description: "Search episodic SQLite memory via native SQLx FTS5.".into(),
            risk: ToolRisk::Safe,
            side_effect: SideEffect::ReadOnly,
            idempotent: true,
            verification_required: false,
        }
    }

    fn execute(&self, args: Value) -> ToolFuture {
        let reader = self.reader.clone();
        Box::pin(async move {
            let query = args
                .get("query")
                .and_then(Value::as_str)
                .map(str::trim)
                .filter(|q| !q.is_empty())
                .ok_or_else(|| ToolExecError {
                    message: "missing non-empty 'query' string".into(),
                    retryable: false,
                })?
                .to_owned();
            let limit = args
                .get("limit")
                .and_then(Value::as_u64)
                .unwrap_or(5)
                .clamp(1, 20) as u32;
            let hits = reader
                .search(&query, None, EpisodeScope::default(), 0.5, limit)
                .await
                .map_err(|e| ToolExecError {
                    message: format!("memory search failed: {e}"),
                    retryable: true,
                })?;
            let items: Vec<Value> = hits
                .into_iter()
                .map(|hit| {
                    json!({
                        "id": hit.episode.id,
                        "content": hit.episode.content,
                        "category": hit.episode.category,
                        "source": hit.episode.source,
                        "occurred_at": hit.episode.occurred_at,
                        "score": hit.fusion_score,
                    })
                })
                .collect();
            let count = items.len();
            Ok(ToolOutput {
                value: json!({"matches": items, "count": count}),
                evidence: vec![Evidence {
                    kind: EvidenceKind::Observation,
                    verified: true,
                    summary: format!("Retrieved {count} memory matches"),
                }],
            })
        })
    }
}

struct WorkspaceListDirTool {
    root: PathBuf,
}

impl ToolHandler for WorkspaceListDirTool {
    fn spec(&self) -> ToolSpec {
        ToolSpec {
            name: "workspace_list_dir".into(),
            description: "List files inside a relative path under the configured workspace root.".into(),
            risk: ToolRisk::Safe,
            side_effect: SideEffect::ReadOnly,
            idempotent: true,
            verification_required: false,
        }
    }

    fn execute(&self, args: Value) -> ToolFuture {
        let root = self.root.clone();
        Box::pin(async move {
            let rel = args.get("path").and_then(Value::as_str).unwrap_or(".");
            let target = resolve_jailed_path(&root, rel)?;
            let mut entries = tokio::fs::read_dir(&target).await.map_err(|e| ToolExecError {
                message: format!("cannot read dir: {e}"),
                retryable: false,
            })?;
            let mut names = Vec::new();
            while let Some(entry) = entries.next_entry().await.map_err(|e| ToolExecError {
                message: format!("dir iteration error: {e}"),
                retryable: false,
            })? {
                if names.len() >= 100 {
                    break;
                }
                names.push(entry.file_name().to_string_lossy().into_owned());
            }
            names.sort();
            Ok(ToolOutput {
                value: json!({"entries": names, "count": names.len()}),
                evidence: vec![Evidence {
                    kind: EvidenceKind::Observation,
                    verified: true,
                    summary: format!("Listed {} entries", names.len()),
                }],
            })
        })
    }
}

struct WorkspaceReadFileTool {
    root: PathBuf,
}

impl ToolHandler for WorkspaceReadFileTool {
    fn spec(&self) -> ToolSpec {
        ToolSpec {
            name: "workspace_read_file".into(),
            description: "Read a UTF-8 file (up to 16 KiB) inside the workspace root.".into(),
            risk: ToolRisk::Safe,
            side_effect: SideEffect::ReadOnly,
            idempotent: true,
            verification_required: false,
        }
    }

    fn execute(&self, args: Value) -> ToolFuture {
        let root = self.root.clone();
        Box::pin(async move {
            let rel = args
                .get("path")
                .and_then(Value::as_str)
                .filter(|s| !s.trim().is_empty())
                .ok_or_else(|| ToolExecError {
                    message: "missing 'path'".into(),
                    retryable: false,
                })?;
            let target = resolve_jailed_path(&root, rel)?;
            let bytes = tokio::fs::read(&target).await.map_err(|e| ToolExecError {
                message: format!("cannot read file: {e}"),
                retryable: false,
            })?;
            if bytes.len() > MAX_READ_BYTES {
                return Err(ToolExecError {
                    message: "file exceeds 16 KiB read limit".into(),
                    retryable: false,
                });
            }
            let content = String::from_utf8(bytes).map_err(|_| ToolExecError {
                message: "file is not valid UTF-8".into(),
                retryable: false,
            })?;
            let byte_len = content.len();
            Ok(ToolOutput {
                value: json!({"path": rel, "content": content, "bytes": byte_len}),
                evidence: vec![Evidence {
                    kind: EvidenceKind::Observation,
                    verified: true,
                    summary: format!("Read {byte_len} UTF-8 bytes"),
                }],
            })
        })
    }
}

struct WorkspaceWriteNoteTool {
    root: PathBuf,
}

impl ToolHandler for WorkspaceWriteNoteTool {
    fn spec(&self) -> ToolSpec {
        ToolSpec {
            name: "workspace_write_note".into(),
            description: "Write a UTF-8 note file inside the workspace root (requires confirmation and postcondition check).".into(),
            risk: ToolRisk::Sensitive,
            side_effect: SideEffect::Mutating,
            idempotent: false,
            verification_required: true,
        }
    }

    fn execute(&self, args: Value) -> ToolFuture {
        let root = self.root.clone();
        Box::pin(async move {
            let rel = args
                .get("path")
                .and_then(Value::as_str)
                .filter(|s| !s.trim().is_empty())
                .ok_or_else(|| ToolExecError {
                    message: "missing 'path'".into(),
                    retryable: false,
                })?;
            let content = args
                .get("content")
                .and_then(Value::as_str)
                .ok_or_else(|| ToolExecError {
                    message: "missing 'content'".into(),
                    retryable: false,
                })?;
            if content.len() > MAX_WRITE_BYTES {
                return Err(ToolExecError {
                    message: "content exceeds 16 KiB write limit".into(),
                    retryable: false,
                });
            }
            let target = resolve_jailed_path(&root, rel)?;
            if let Some(parent) = target.parent() {
                tokio::fs::create_dir_all(parent).await.map_err(|e| ToolExecError {
                    message: format!("cannot create parent directory: {e}"),
                    retryable: false,
                })?;
            }
            tokio::fs::write(&target, content.as_bytes())
                .await
                .map_err(|e| ToolExecError {
                    message: format!("write failed: {e}"),
                    retryable: false,
                })?;
            // Postcondition verification: read back and confirm exact bytes persisted.
            let verify_bytes = tokio::fs::read(&target).await.map_err(|e| ToolExecError {
                message: format!("postcondition read-back failed: {e}"),
                retryable: false,
            })?;
            let verified = verify_bytes == content.as_bytes();
            Ok(ToolOutput {
                value: json!({"path": rel, "bytes_written": verify_bytes.len(), "verified": verified}),
                evidence: vec![Evidence {
                    kind: EvidenceKind::Postcondition,
                    verified,
                    summary: format!("Verified {} written bytes on disk", verify_bytes.len()),
                }],
            })
        })
    }
}

fn resolve_jailed_path(root: &Path, relative: &str) -> Result<PathBuf, ToolExecError> {
    let rel_path = Path::new(relative);
    if rel_path.is_absolute() {
        return Err(ToolExecError {
            message: "absolute paths are forbidden".into(),
            retryable: false,
        });
    }
    let mut clean = PathBuf::new();
    for comp in rel_path.components() {
        match comp {
            Component::CurDir => {}
            Component::Normal(part) => clean.push(part),
            Component::ParentDir | Component::RootDir | Component::Prefix(_) => {
                return Err(ToolExecError {
                    message: "path traversal outside workspace is forbidden".into(),
                    retryable: false,
                });
            }
        }
    }
    Ok(root.join(clean))
}

struct MemoryReadBlocksTool {
    store: Arc<CoreMemoryStore>,
}

impl ToolHandler for MemoryReadBlocksTool {
    fn spec(&self) -> ToolSpec {
        ToolSpec {
            name: "memory_read_blocks".into(),
            description: "Read Letta-style core memory blocks (`core_self_beliefs`, `core_user_hoan_thien`, `core_active_projects`, `core_running_jokes`).".into(),
            risk: ToolRisk::Safe,
            side_effect: SideEffect::ReadOnly,
            idempotent: true,
            verification_required: false,
        }
    }

    fn execute(&self, args: Value) -> ToolFuture {
        let store = self.store.clone();
        Box::pin(async move {
            if let Some(label) = args
                .get("label")
                .and_then(Value::as_str)
                .map(str::trim)
                .filter(|s| !s.is_empty())
            {
                let block = store
                    .get_block(label)
                    .await
                    .map_err(map_core_memory_error)?;
                let found = block.is_some();
                return Ok(ToolOutput {
                    value: json!({
                        "found": found,
                        "block": block,
                    }),
                    evidence: vec![Evidence {
                        kind: EvidenceKind::Observation,
                        verified: true,
                        summary: format!("Read core memory block '{label}' (found={found})"),
                    }],
                });
            }

            let blocks = store.list_blocks().await.map_err(map_core_memory_error)?;
            let count = blocks.len();
            Ok(ToolOutput {
                value: json!({
                    "count": count,
                    "blocks": blocks,
                }),
                evidence: vec![Evidence {
                    kind: EvidenceKind::Observation,
                    verified: true,
                    summary: format!("Listed {count} core memory blocks"),
                }],
            })
        })
    }
}

struct MemoryEditBlockTool {
    store: Arc<CoreMemoryStore>,
}

impl ToolHandler for MemoryEditBlockTool {
    fn spec(&self) -> ToolSpec {
        ToolSpec {
            name: "memory_edit_block".into(),
            description: "Append, replace, or set content in a Letta-style core memory block with SecretSanitizer and postcondition read-back.".into(),
            risk: ToolRisk::Sensitive,
            side_effect: SideEffect::Mutating,
            idempotent: false,
            verification_required: true,
        }
    }

    fn execute(&self, args: Value) -> ToolFuture {
        let store = self.store.clone();
        Box::pin(async move {
            let operation = args
                .get("operation")
                .and_then(Value::as_str)
                .map(|s| s.trim().to_ascii_lowercase())
                .filter(|s| !s.is_empty())
                .unwrap_or_else(|| {
                    if args.get("old_text").is_some() {
                        "replace".into()
                    } else if args.get("content").is_some() {
                        "set".into()
                    } else {
                        "append".into()
                    }
                });

            let label = args
                .get("label")
                .and_then(Value::as_str)
                .map(str::trim)
                .filter(|s| !s.is_empty())
                .ok_or_else(|| ToolExecError {
                    message: "missing non-empty 'label'".into(),
                    retryable: false,
                })?;

            let updated_at = args
                .get("updated_at")
                .and_then(Value::as_str)
                .map(str::trim)
                .filter(|s| !s.is_empty())
                .map(ToOwned::to_owned)
                .unwrap_or_else(unix_timestamp_string);

            let updated = match operation.as_str() {
                "append" => {
                    let addition = args
                        .get("addition")
                        .or_else(|| args.get("content"))
                        .and_then(Value::as_str)
                        .ok_or_else(|| ToolExecError {
                            message: "missing 'addition' for append operation".into(),
                            retryable: false,
                        })?;
                    store
                        .append(label, addition, &updated_at)
                        .await
                        .map_err(map_core_memory_error)?
                }
                "replace" => {
                    let old_text = args
                        .get("old_text")
                        .and_then(Value::as_str)
                        .ok_or_else(|| ToolExecError {
                            message: "missing 'old_text' for replace operation".into(),
                            retryable: false,
                        })?;
                    let new_text = args
                        .get("new_text")
                        .and_then(Value::as_str)
                        .unwrap_or("");
                    store
                        .replace(label, old_text, new_text, &updated_at)
                        .await
                        .map_err(map_core_memory_error)?
                }
                "set" | "overwrite" => {
                    let content = args
                        .get("content")
                        .and_then(Value::as_str)
                        .ok_or_else(|| ToolExecError {
                            message: "missing 'content' for set operation".into(),
                            retryable: false,
                        })?;
                    store
                        .set_content(label, content, &updated_at)
                        .await
                        .map_err(map_core_memory_error)?
                }
                other => {
                    return Err(ToolExecError {
                        message: format!(
                            "unsupported operation '{other}'; expected append, replace, or set"
                        ),
                        retryable: false,
                    });
                }
            };

            // Postcondition verification: read back persisted block and verify exact state.
            let persisted = store
                .get_block(&updated.label)
                .await
                .map_err(map_core_memory_error)?;
            let verified = persisted.as_ref() == Some(&updated);

            Ok(ToolOutput {
                value: json!({
                    "operation": operation,
                    "block": updated,
                    "verified": verified,
                }),
                evidence: vec![Evidence {
                    kind: EvidenceKind::Postcondition,
                    verified,
                    summary: format!(
                        "Verified core memory block '{}' ({}/{})",
                        updated.label, updated.char_count, updated.char_limit
                    ),
                }],
            })
        })
    }
}

fn map_core_memory_error(err: CoreMemoryError) -> ToolExecError {
    let retryable = matches!(err, CoreMemoryError::Sqlx(_));
    ToolExecError {
        message: err.to_string(),
        retryable,
    }
}

fn unix_timestamp_string() -> String {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs().to_string())
        .unwrap_or_else(|_| "0".into())
}

#[cfg(test)]
mod tests {
    use std::collections::BTreeSet;

    use super::*;
    use crate::{
        autonomy_dial::{AutonomyLevel, KillSwitch},
        executor::{ApprovalGrant, ToolExecutor, ToolStatus},
        policy::{PolicyGateDecision, ToolPolicy},
    };
    use yuna_memory::core_blocks::CORE_ACTIVE_PROJECTS;

    #[tokio::test]
    async fn memory_edit_block_append_replace_and_rejects_secrets() {
        let dir = tempfile::tempdir().expect("tempdir");
        let db_path = dir.path().join("core_tools.db");
        let store = Arc::new(CoreMemoryStore::open(&db_path).await.expect("open store"));

        let mut reg = ToolRegistry::new();
        register_default_tools(&mut reg, None, None);
        register_core_memory_tools(&mut reg, store.clone());

        let policy = ToolPolicy {
            enabled: true,
            allowed: ["memory_read_blocks", "memory_edit_block"]
                .into_iter()
                .map(str::to_string)
                .collect(),
            allow_all: false,
            auto_approve: BTreeSet::from([ToolRisk::Safe, ToolRisk::Sensitive]),
            timeout_secs: 15,
            autonomy_level: AutonomyLevel::L3,
            kill_switch: None,
        };
        let executor = ToolExecutor::new(reg, policy);

        // Append
        let res = executor
            .execute(
                "memory_edit_block",
                json!({
                    "operation": "append",
                    "label": CORE_ACTIVE_PROJECTS,
                    "addition": "YUNA v2.2 Rust-First",
                    "updated_at": "2026-12-06T15:00:00Z"
                }),
                None,
            )
            .await;
        assert_eq!(res.status, ToolStatus::Succeeded);
        assert_eq!(res.output["verified"], json!(true));
        assert_eq!(
            res.output["block"]["content"],
            json!("YUNA v2.2 Rust-First")
        );

        // Secret rejection must fail cleanly without mutating block
        let secret_res = executor
            .execute(
                "memory_edit_block",
                json!({
                    "operation": "append",
                    "label": CORE_ACTIVE_PROJECTS,
                    "addition": "token sk-1234567890abcdef"
                }),
                None,
            )
            .await;
        assert_eq!(secret_res.status, ToolStatus::Failed);

        // Read back and verify original content intact
        let read_res = executor
            .execute(
                "memory_read_blocks",
                json!({"label": CORE_ACTIVE_PROJECTS}),
                None,
            )
            .await;
        assert_eq!(read_res.status, ToolStatus::Succeeded);
        assert_eq!(
            read_res.output["block"]["content"],
            json!("YUNA v2.2 Rust-First")
        );

        // Replace
        let rep_res = executor
            .execute(
                "memory_edit_block",
                json!({
                    "operation": "replace",
                    "label": CORE_ACTIVE_PROJECTS,
                    "old_text": "Rust-First",
                    "new_text": "Free-Will Rust"
                }),
                None,
            )
            .await;
        assert_eq!(rep_res.status, ToolStatus::Succeeded);
        assert_eq!(
            rep_res.output["block"]["content"],
            json!("YUNA v2.2 Free-Will Rust")
        );
    }

    #[tokio::test]
    async fn memory_edit_block_respects_autonomy_dial_and_kill_switch() {
        let dir = tempfile::tempdir().expect("tempdir");
        let db_path = dir.path().join("dial_tools.db");
        let store = Arc::new(CoreMemoryStore::open(&db_path).await.expect("open store"));

        let mut reg = ToolRegistry::new();
        register_core_memory_tools(&mut reg, store.clone());

        let ks = KillSwitch::new();
        let l1_policy = ToolPolicy {
            enabled: true,
            allowed: ["memory_read_blocks", "memory_edit_block"]
                .into_iter()
                .map(str::to_string)
                .collect(),
            allow_all: false,
            auto_approve: BTreeSet::from([ToolRisk::Safe]),
            timeout_secs: 15,
            autonomy_level: AutonomyLevel::L1,
            kill_switch: Some(ks.clone()),
        };
        let l1_exec = ToolExecutor::new(reg, l1_policy);

        // L1 allows Safe ReadOnly autonomously
        assert_eq!(
            l1_exec.policy().evaluate_gates(
                "memory_read_blocks",
                true,
                ToolRisk::Safe,
                SideEffect::ReadOnly,
                &json!({}),
                false,
                true,
            ),
            PolicyGateDecision::Allow
        );
        let read_l1 = l1_exec
            .execute("memory_read_blocks", json!({}), None)
            .await;
        assert_eq!(read_l1.status, ToolStatus::Succeeded);

        // L1 denies Sensitive Mutating autonomously
        let edit_args = json!({
            "operation": "append",
            "label": CORE_ACTIVE_PROJECTS,
            "addition": "blocked"
        });
        assert!(matches!(
            l1_exec.policy().evaluate_gates(
                "memory_edit_block",
                true,
                ToolRisk::Sensitive,
                SideEffect::Mutating,
                &edit_args,
                false,
                true,
            ),
            PolicyGateDecision::Denied {
                code: "autonomy_level_blocked",
                ..
            }
        ));

        // Explicit non-autonomous call without approval asks confirmation
        let manual_no_grant = l1_exec
            .execute(
                "memory_edit_block",
                json!({"operation": "append", "label": CORE_ACTIVE_PROJECTS, "addition": "needs confirm"}),
                None,
            )
            .await;
        assert_eq!(manual_no_grant.status, ToolStatus::ConfirmationRequired);

        // Triggering Kill-Switch blocks even reads
        ks.trigger("emergency stop");
        let killed = l1_exec
            .execute(
                "memory_read_blocks",
                json!({}),
                Some(&ApprovalGrant {
                    approval_id: "a1".into(),
                    fingerprint: "ignored".into(),
                }),
            )
            .await;
        assert_eq!(killed.status, ToolStatus::Denied);
    }
}
