use std::{
    path::{Component, Path, PathBuf},
    sync::Arc,
};

use serde_json::{Value, json};
use yuna_memory::{episodes::EpisodeScope, hybrid::HybridReader};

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
