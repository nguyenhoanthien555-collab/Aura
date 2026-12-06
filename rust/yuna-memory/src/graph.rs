use std::collections::HashSet;
use std::fmt;
use std::path::Path;

use serde::{Deserialize, Serialize};
use sqlx::{QueryBuilder, Row, Sqlite, SqliteConnection, SqlitePool};

use crate::core_blocks::{SecretSanitizer, SecretViolation};

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct EntityNode {
    pub id: i64,
    pub name: String,
    pub entity_type: String,
    pub description: String,
    pub properties_json: String,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct TemporalRelation {
    pub id: i64,
    pub source_id: i64,
    pub source_name: String,
    pub relation: String,
    pub target_id: i64,
    pub target_name: String,
    pub confidence: f64,
    pub source: String,
    pub created_at: String,
    pub valid_from: Option<String>,
    pub valid_to: Option<String>,
    pub invalidated_at: Option<String>,
    pub supersedes_id: Option<i64>,
    pub evidence_episode_id: Option<i64>,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct SubgraphTriple {
    pub id: i64,
    pub source: String,
    pub relation: String,
    pub target: String,
    pub confidence: f64,
    pub valid_from: Option<String>,
    pub valid_to: Option<String>,
    pub invalidated_at: Option<String>,
    pub supersedes_id: Option<i64>,
    pub evidence_episode_id: Option<i64>,
}

#[derive(Clone, Copy, Debug)]
pub struct UpsertRelationInput<'a> {
    pub source_name: &'a str,
    pub relation: &'a str,
    pub target_name: &'a str,
    pub confidence: f64,
    pub source: &'a str,
    pub valid_from: &'a str,
    pub evidence_episode_id: Option<i64>,
    /// When true (default), active edges with the same `(source, relation)` and
    /// a different target are non-destructively closed (`valid_to` & `invalidated_at`)
    /// and linked via `supersedes_id`.
    pub supersede_contradictions: bool,
}

impl<'a> UpsertRelationInput<'a> {
    pub fn new(
        source_name: &'a str,
        relation: &'a str,
        target_name: &'a str,
        valid_from: &'a str,
    ) -> Self {
        Self {
            source_name,
            relation,
            target_name,
            confidence: 1.0,
            source: "user",
            valid_from,
            evidence_episode_id: None,
            supersede_contradictions: true,
        }
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct UpsertRelationOutcome {
    pub relation: TemporalRelation,
    pub invalidated_ids: Vec<i64>,
    pub created_new: bool,
}

#[derive(Debug)]
pub enum GraphError {
    Sqlx(sqlx::Error),
    InvalidInput(String),
    SecretRejected(SecretViolation),
}

impl fmt::Display for GraphError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Sqlx(err) => write!(f, "sqlite error: {err}"),
            Self::InvalidInput(msg) => write!(f, "invalid graph input: {msg}"),
            Self::SecretRejected(v) => write!(f, "secret rejected by SecretSanitizer: {v}"),
        }
    }
}

impl std::error::Error for GraphError {}

impl From<sqlx::Error> for GraphError {
    fn from(err: sqlx::Error) -> Self {
        Self::Sqlx(err)
    }
}

pub fn normalize_entity_name(name: &str) -> String {
    name.trim().to_string()
}

pub fn normalize_relation_type(rel: &str) -> String {
    let clean: String = rel
        .trim()
        .chars()
        .map(|c| if c == ' ' || c == '-' { '_' } else { c })
        .collect::<String>()
        .to_ascii_uppercase();
    if clean.is_empty() {
        "RELATED_TO".to_string()
    } else {
        clean
    }
}

const TEMPORAL_COLUMNS: &[(&str, &str)] = &[
    ("valid_from", "TEXT"),
    ("valid_to", "TEXT"),
    ("invalidated_at", "TEXT"),
    ("supersedes_id", "INTEGER"),
    ("confidence", "REAL NOT NULL DEFAULT 1.0"),
    ("evidence_episode_id", "INTEGER"),
];

const ACTIVE_EDGE_PREDICATE: &str =
    "er.invalidated_at IS NULL AND (er.valid_to IS NULL OR trim(er.valid_to) = '')";

const RELATION_SELECT_COLUMNS: &str = "er.id, er.source_id, src.name AS source_name, er.relation,
    er.target_id, tgt.name AS target_name, er.confidence, er.source, er.created_at,
    er.valid_from, er.valid_to, er.invalidated_at, er.supersedes_id, er.evidence_episode_id";

/// Idempotent schema creation and additive `ALTER TABLE` migration for
/// `entity_nodes` and `entity_relations`. Never modifies `PRAGMA user_version`.
pub async fn migrate_graph(conn: &mut SqliteConnection) -> Result<(), sqlx::Error> {
    sqlx::query(
        "CREATE TABLE IF NOT EXISTS entity_nodes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name VARCHAR(128) NOT NULL UNIQUE,
            entity_type VARCHAR(32) NOT NULL DEFAULT 'CONCEPT',
            description TEXT NOT NULL DEFAULT '',
            properties_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT ''
        )",
    )
    .execute(&mut *conn)
    .await?;

    sqlx::query("CREATE INDEX IF NOT EXISTS ix_entity_nodes_name ON entity_nodes (name)")
        .execute(&mut *conn)
        .await?;
    sqlx::query("CREATE INDEX IF NOT EXISTS ix_entity_nodes_type ON entity_nodes (entity_type)")
        .execute(&mut *conn)
        .await?;

    sqlx::query(
        "CREATE TABLE IF NOT EXISTS entity_relations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_id INTEGER NOT NULL REFERENCES entity_nodes(id) ON DELETE CASCADE,
            relation VARCHAR(64) NOT NULL,
            target_id INTEGER NOT NULL REFERENCES entity_nodes(id) ON DELETE CASCADE,
            confidence REAL NOT NULL DEFAULT 1.0,
            source VARCHAR(32) NOT NULL DEFAULT 'user',
            created_at TEXT NOT NULL DEFAULT '',
            valid_from TEXT,
            valid_to TEXT,
            invalidated_at TEXT,
            supersedes_id INTEGER,
            evidence_episode_id INTEGER
        )",
    )
    .execute(&mut *conn)
    .await?;

    let existing_cols: HashSet<String> = sqlx::query_scalar(
        "SELECT lower(name) FROM pragma_table_info('entity_relations', 'main')",
    )
    .fetch_all(&mut *conn)
    .await?
    .into_iter()
    .collect();

    for &(col_name, col_def) in TEMPORAL_COLUMNS {
        if !existing_cols.contains(col_name) {
            let ddl = format!("ALTER TABLE entity_relations ADD COLUMN {col_name} {col_def}");
            sqlx::query(&ddl).execute(&mut *conn).await?;
        }
    }

    sqlx::query("CREATE INDEX IF NOT EXISTS ix_relation_source ON entity_relations (source_id)")
        .execute(&mut *conn)
        .await?;
    sqlx::query("CREATE INDEX IF NOT EXISTS ix_relation_target ON entity_relations (target_id)")
        .execute(&mut *conn)
        .await?;
    sqlx::query(
        "CREATE INDEX IF NOT EXISTS ix_entity_relations_relation ON entity_relations (relation)",
    )
    .execute(&mut *conn)
    .await?;
    sqlx::query(
        "CREATE INDEX IF NOT EXISTS ix_entity_relations_active
         ON entity_relations (source_id, relation, invalidated_at, valid_to)",
    )
    .execute(&mut *conn)
    .await?;

    Ok(())
}

/// SQLx-backed Bi-Temporal Knowledge Graph store compatible with legacy
/// `entity_nodes` and `entity_relations` SQLite databases.
#[derive(Clone)]
pub struct TemporalGraphStore {
    db: SqlitePool,
}

impl TemporalGraphStore {
    pub async fn open(path: &Path) -> Result<Self, GraphError> {
        let db = crate::open_rw_pool(path, true, 4).await?;
        Self::from_pool(db).await
    }

    pub async fn from_pool(db: SqlitePool) -> Result<Self, GraphError> {
        let mut conn = db.acquire().await?;
        migrate_graph(&mut conn).await?;
        drop(conn);
        Ok(Self { db })
    }

    pub fn pool(&self) -> &SqlitePool {
        &self.db
    }

    pub async fn close(&self) {
        self.db.close().await;
    }

    pub async fn upsert_entity(
        &self,
        name: &str,
        entity_type: &str,
        description: &str,
        properties_json: &str,
        now_iso: &str,
    ) -> Result<EntityNode, GraphError> {
        let clean_name = normalize_entity_name(name);
        if clean_name.is_empty() {
            return Err(GraphError::InvalidInput(
                "entity name cannot be empty".into(),
            ));
        }
        SecretSanitizer::inspect(&clean_name).map_err(GraphError::SecretRejected)?;
        SecretSanitizer::inspect(description).map_err(GraphError::SecretRejected)?;

        let clean_type = if entity_type.trim().is_empty() {
            "CONCEPT".to_string()
        } else {
            entity_type.trim().to_ascii_uppercase()
        };
        let props = if properties_json.trim().is_empty() {
            "{}"
        } else {
            properties_json.trim()
        };

        let mut tx = self.db.begin().await?;
        let existing_id: Option<i64> =
            sqlx::query_scalar("SELECT id FROM entity_nodes WHERE lower(name) = lower(?)")
                .bind(&clean_name)
                .fetch_optional(&mut *tx)
                .await?;

        let node_id = if let Some(id) = existing_id {
            sqlx::query(
                "UPDATE entity_nodes
                 SET entity_type = ?,
                     description = CASE WHEN ? != '' THEN ? ELSE description END,
                     properties_json = CASE WHEN ? != '{}' THEN ? ELSE properties_json END,
                     updated_at = ?
                 WHERE id = ?",
            )
            .bind(&clean_type)
            .bind(description.trim())
            .bind(description.trim())
            .bind(props)
            .bind(props)
            .bind(now_iso.trim())
            .bind(id)
            .execute(&mut *tx)
            .await?;
            id
        } else {
            sqlx::query_scalar(
                "INSERT INTO entity_nodes (name, entity_type, description, properties_json, created_at, updated_at)
                 VALUES (?, ?, ?, ?, ?, ?)
                 RETURNING id",
            )
            .bind(&clean_name)
            .bind(&clean_type)
            .bind(description.trim())
            .bind(props)
            .bind(now_iso.trim())
            .bind(now_iso.trim())
            .fetch_one(&mut *tx)
            .await?
        };

        let node = fetch_entity_by_id(&mut tx, node_id).await?;
        tx.commit().await?;
        Ok(node)
    }

    pub async fn get_entity(&self, name: &str) -> Result<Option<EntityNode>, GraphError> {
        let clean = normalize_entity_name(name);
        if clean.is_empty() {
            return Ok(None);
        }
        let row = sqlx::query(
            "SELECT id, name, entity_type, description, properties_json, created_at, updated_at
             FROM entity_nodes WHERE lower(name) = lower(?)",
        )
        .bind(&clean)
        .fetch_optional(&self.db)
        .await?;
        row.map(entity_from_row).transpose().map_err(GraphError::Sqlx)
    }

    /// Upsert a bi-temporal edge. Contradicting active edges (same source &
    /// relation with a different target when `supersede_contradictions` is true)
    /// are non-destructively closed by setting `valid_to` and `invalidated_at`,
    /// and the new edge records `supersedes_id` pointing to the closed edge.
    pub async fn upsert_temporal_relation(
        &self,
        input: UpsertRelationInput<'_>,
    ) -> Result<UpsertRelationOutcome, GraphError> {
        let src_name = normalize_entity_name(input.source_name);
        let tgt_name = normalize_entity_name(input.target_name);
        if src_name.is_empty() || tgt_name.is_empty() || src_name.eq_ignore_ascii_case(&tgt_name) {
            return Err(GraphError::InvalidInput(
                "source and target must be non-empty distinct entities".into(),
            ));
        }
        SecretSanitizer::inspect(&src_name).map_err(GraphError::SecretRejected)?;
        SecretSanitizer::inspect(&tgt_name).map_err(GraphError::SecretRejected)?;

        let rel_type = normalize_relation_type(input.relation);
        let valid_from = input.valid_from.trim();
        if valid_from.is_empty() {
            return Err(GraphError::InvalidInput(
                "valid_from timestamp cannot be empty".into(),
            ));
        }
        let confidence = if input.confidence.is_finite() {
            input.confidence.clamp(0.0, 1.0)
        } else {
            1.0
        };
        let provenance = if input.source.trim().is_empty() {
            "user"
        } else {
            input.source.trim()
        };

        let mut tx = self.db.begin().await?;
        let src_id = ensure_entity_tx(&mut tx, &src_name, valid_from).await?;
        let tgt_id = ensure_entity_tx(&mut tx, &tgt_name, valid_from).await?;

        let mut invalidated_ids = Vec::new();
        if input.supersede_contradictions {
            let query = format!(
                "SELECT er.id FROM entity_relations AS er
                 WHERE er.source_id = ? AND er.relation = ? AND er.target_id != ?
                   AND {ACTIVE_EDGE_PREDICATE}
                 ORDER BY er.id DESC"
            );
            let contradicting: Vec<i64> = sqlx::query_scalar(&query)
                .bind(src_id)
                .bind(&rel_type)
                .bind(tgt_id)
                .fetch_all(&mut *tx)
                .await?;

            for old_id in contradicting {
                sqlx::query(
                    "UPDATE entity_relations
                     SET valid_to = COALESCE(NULLIF(valid_to, ''), ?),
                         invalidated_at = ?
                     WHERE id = ?",
                )
                .bind(valid_from)
                .bind(valid_from)
                .bind(old_id)
                .execute(&mut *tx)
                .await?;
                invalidated_ids.push(old_id);
            }
        }

        let active_same_query = format!(
            "SELECT er.id FROM entity_relations AS er
             WHERE er.source_id = ? AND er.relation = ? AND er.target_id = ?
               AND {ACTIVE_EDGE_PREDICATE}
             ORDER BY er.id DESC LIMIT 1"
        );
        let existing_active_id: Option<i64> = sqlx::query_scalar(&active_same_query)
            .bind(src_id)
            .bind(&rel_type)
            .bind(tgt_id)
            .fetch_optional(&mut *tx)
            .await?;

        let (edge_id, created_new) = if let Some(active_id) = existing_active_id {
            sqlx::query(
                "UPDATE entity_relations
                 SET confidence = ?,
                     source = ?,
                     valid_from = COALESCE(NULLIF(valid_from, ''), ?),
                     evidence_episode_id = COALESCE(?, evidence_episode_id),
                     supersedes_id = COALESCE(supersedes_id, ?)
                 WHERE id = ?",
            )
            .bind(confidence)
            .bind(provenance)
            .bind(valid_from)
            .bind(input.evidence_episode_id)
            .bind(invalidated_ids.first().copied())
            .bind(active_id)
            .execute(&mut *tx)
            .await?;
            (active_id, false)
        } else {
            let supersedes_id = if !invalidated_ids.is_empty() {
                invalidated_ids.first().copied()
            } else {
                sqlx::query_scalar(
                    "SELECT id FROM entity_relations
                     WHERE source_id = ? AND relation = ? AND target_id = ?
                       AND (invalidated_at IS NOT NULL OR (valid_to IS NOT NULL AND trim(valid_to) != ''))
                     ORDER BY id DESC LIMIT 1",
                )
                .bind(src_id)
                .bind(&rel_type)
                .bind(tgt_id)
                .fetch_optional(&mut *tx)
                .await?
            };

            let insert_res = sqlx::query_scalar::<_, i64>(
                "INSERT INTO entity_relations
                    (source_id, relation, target_id, confidence, source, created_at,
                     valid_from, valid_to, invalidated_at, supersedes_id, evidence_episode_id)
                 VALUES (?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?, ?)
                 RETURNING id",
            )
            .bind(src_id)
            .bind(&rel_type)
            .bind(tgt_id)
            .bind(confidence)
            .bind(provenance)
            .bind(valid_from)
            .bind(valid_from)
            .bind(supersedes_id)
            .bind(input.evidence_episode_id)
            .fetch_one(&mut *tx)
            .await;

            match insert_res {
                Ok(new_id) => (new_id, true),
                Err(err) if is_unique_constraint_err(&err) => {
                    // Legacy DBs created with `UNIQUE(source_id, relation, target_id)` cannot hold
                    // two rows for the exact same triple; reactivate the existing row safely.
                    let existing_id: i64 = sqlx::query_scalar(
                        "SELECT id FROM entity_relations
                         WHERE source_id = ? AND relation = ? AND target_id = ?
                         ORDER BY id DESC LIMIT 1",
                    )
                    .bind(src_id)
                    .bind(&rel_type)
                    .bind(tgt_id)
                    .fetch_one(&mut *tx)
                    .await?;
                    let safe_supersedes = supersedes_id.filter(|&id| id != existing_id);
                    sqlx::query(
                        "UPDATE entity_relations
                         SET confidence = ?, source = ?, valid_from = ?, valid_to = NULL,
                             invalidated_at = NULL, supersedes_id = ?,
                             evidence_episode_id = COALESCE(?, evidence_episode_id)
                         WHERE id = ?",
                    )
                    .bind(confidence)
                    .bind(provenance)
                    .bind(valid_from)
                    .bind(safe_supersedes)
                    .bind(input.evidence_episode_id)
                    .bind(existing_id)
                    .execute(&mut *tx)
                    .await?;
                    (existing_id, false)
                }
                Err(err) => return Err(GraphError::Sqlx(err)),
            }
        };

        let relation = fetch_relation_by_id(&mut tx, edge_id).await?;
        tx.commit().await?;
        Ok(UpsertRelationOutcome {
            relation,
            invalidated_ids,
            created_new,
        })
    }

    pub async fn invalidate_relation(
        &self,
        relation_id: i64,
        invalidated_at: &str,
    ) -> Result<bool, GraphError> {
        let ts = invalidated_at.trim();
        if ts.is_empty() {
            return Err(GraphError::InvalidInput(
                "invalidated_at timestamp cannot be empty".into(),
            ));
        }
        let res = sqlx::query(
            "UPDATE entity_relations
             SET valid_to = COALESCE(NULLIF(valid_to, ''), ?),
                 invalidated_at = ?
             WHERE id = ? AND invalidated_at IS NULL",
        )
        .bind(ts)
        .bind(ts)
        .bind(relation_id)
        .execute(&self.db)
        .await?;
        Ok(res.rows_affected() > 0)
    }

    /// Retrieve up to `limit` most confident currently active triples across the graph.
    pub async fn list_recent_active_triples(
        &self,
        limit: u32,
    ) -> Result<Vec<SubgraphTriple>, GraphError> {
        if limit == 0 {
            return Ok(Vec::new());
        }
        let statement = format!(
            "SELECT {RELATION_SELECT_COLUMNS}
             FROM entity_relations AS er
             JOIN entity_nodes AS src ON src.id = er.source_id
             JOIN entity_nodes AS tgt ON tgt.id = er.target_id
             WHERE {ACTIVE_EDGE_PREDICATE}
             ORDER BY er.confidence DESC, er.id DESC
             LIMIT ?"
        );
        let rows = sqlx::query(&statement)
            .bind(i64::from(limit.min(200)))
            .fetch_all(&self.db)
            .await?;
        rows.into_iter()
            .map(|row| {
                let rel = relation_from_row(row)?;
                Ok(SubgraphTriple {
                    id: rel.id,
                    source: rel.source_name,
                    relation: rel.relation,
                    target: rel.target_name,
                    confidence: rel.confidence,
                    valid_from: rel.valid_from,
                    valid_to: rel.valid_to,
                    invalidated_at: rel.invalidated_at,
                    supersedes_id: rel.supersedes_id,
                    evidence_episode_id: rel.evidence_episode_id,
                })
            })
            .collect::<Result<Vec<_>, sqlx::Error>>()
            .map_err(GraphError::Sqlx)
    }

    /// Retrieve 1-hop currently active edges touching any of `entity_names`.
    pub async fn query_active_subgraph(
        &self,
        entity_names: &[&str],
        limit: u32,
    ) -> Result<Vec<SubgraphTriple>, GraphError> {
        self.query_subgraph_filtered(entity_names, None, None, limit)
            .await
    }

    /// Point-in-time historical 1-hop query: returns edges whose fact validity
    /// window `[valid_from, valid_to)` covers `as_of_iso` (using `created_at`
    /// when `valid_from` is null for legacy rows).
    pub async fn query_subgraph_at(
        &self,
        entity_names: &[&str],
        as_of_iso: &str,
        limit: u32,
    ) -> Result<Vec<SubgraphTriple>, GraphError> {
        let ts = as_of_iso.trim();
        if ts.is_empty() {
            return Err(GraphError::InvalidInput(
                "as_of_iso timestamp cannot be empty".into(),
            ));
        }
        self.query_subgraph_filtered(entity_names, Some(ts), None, limit)
            .await
    }

    /// Full bi-temporal 1-hop query: edges valid at `valid_at_iso` AND known to
    /// the system at `known_at_iso` (`created_at <= known_at < invalidated_at`).
    pub async fn query_bitemporal_subgraph(
        &self,
        entity_names: &[&str],
        valid_at_iso: &str,
        known_at_iso: &str,
        limit: u32,
    ) -> Result<Vec<SubgraphTriple>, GraphError> {
        let valid_at = valid_at_iso.trim();
        let known_at = known_at_iso.trim();
        if valid_at.is_empty() || known_at.is_empty() {
            return Err(GraphError::InvalidInput(
                "bi-temporal timestamps cannot be empty".into(),
            ));
        }
        self.query_subgraph_filtered(entity_names, Some(valid_at), Some(known_at), limit)
            .await
    }

    /// Return the full chronological edge history (active + invalidated) for a
    /// `(source_name, relation)` pair.
    pub async fn get_relation_history(
        &self,
        source_name: &str,
        relation: &str,
    ) -> Result<Vec<TemporalRelation>, GraphError> {
        let clean_src = normalize_entity_name(source_name);
        if clean_src.is_empty() {
            return Ok(Vec::new());
        }
        let rel_type = normalize_relation_type(relation);
        let statement = format!(
            "SELECT {RELATION_SELECT_COLUMNS}
             FROM entity_relations AS er
             JOIN entity_nodes AS src ON src.id = er.source_id
             JOIN entity_nodes AS tgt ON tgt.id = er.target_id
             WHERE lower(src.name) = lower(?) AND er.relation = ?
             ORDER BY er.id ASC"
        );
        let rows = sqlx::query(&statement)
            .bind(&clean_src)
            .bind(&rel_type)
            .fetch_all(&self.db)
            .await?;
        rows.into_iter()
            .map(relation_from_row)
            .collect::<Result<Vec<_>, _>>()
            .map_err(GraphError::Sqlx)
    }

    async fn query_subgraph_filtered(
        &self,
        entity_names: &[&str],
        valid_at: Option<&str>,
        known_at: Option<&str>,
        limit: u32,
    ) -> Result<Vec<SubgraphTriple>, GraphError> {
        if limit == 0 {
            return Ok(Vec::new());
        }
        let clean_names: Vec<String> = entity_names
            .iter()
            .map(|n| n.trim().to_lowercase())
            .filter(|n| !n.is_empty())
            .collect();
        if clean_names.is_empty() {
            return Ok(Vec::new());
        }

        let seed_ids = find_seed_ids(&self.db, &clean_names).await?;
        if seed_ids.is_empty() {
            return Ok(Vec::new());
        }

        let mut qb = QueryBuilder::<Sqlite>::new(format!(
            "SELECT {RELATION_SELECT_COLUMNS}
             FROM entity_relations AS er
             JOIN entity_nodes AS src ON src.id = er.source_id
             JOIN entity_nodes AS tgt ON tgt.id = er.target_id
             WHERE (er.source_id IN ("
        ));
        push_id_list(&mut qb, &seed_ids);
        qb.push(") OR er.target_id IN (");
        push_id_list(&mut qb, &seed_ids);
        qb.push("))");

        match (valid_at, known_at) {
            (None, None) => {
                qb.push(" AND ");
                qb.push(ACTIVE_EDGE_PREDICATE);
            }
            (Some(v_ts), None) => {
                push_time_window_filter(
                    &mut qb,
                    "COALESCE(NULLIF(er.valid_from, ''), er.created_at)",
                    "er.valid_to",
                    v_ts,
                );
            }
            (Some(v_ts), Some(k_ts)) => {
                push_time_window_filter(
                    &mut qb,
                    "COALESCE(NULLIF(er.valid_from, ''), er.created_at)",
                    "er.valid_to",
                    v_ts,
                );
                push_time_window_filter(&mut qb, "er.created_at", "er.invalidated_at", k_ts);
            }
            (None, Some(k_ts)) => {
                push_time_window_filter(&mut qb, "er.created_at", "er.invalidated_at", k_ts);
            }
        }

        qb.push(" ORDER BY er.confidence DESC, er.id DESC LIMIT ");
        qb.push_bind(i64::from(limit.min(200)));

        let rows = qb.build().fetch_all(&self.db).await?;
        rows.into_iter()
            .map(|row| {
                let rel = relation_from_row(row)?;
                Ok(SubgraphTriple {
                    id: rel.id,
                    source: rel.source_name,
                    relation: rel.relation,
                    target: rel.target_name,
                    confidence: rel.confidence,
                    valid_from: rel.valid_from,
                    valid_to: rel.valid_to,
                    invalidated_at: rel.invalidated_at,
                    supersedes_id: rel.supersedes_id,
                    evidence_episode_id: rel.evidence_episode_id,
                })
            })
            .collect::<Result<Vec<_>, sqlx::Error>>()
            .map_err(GraphError::Sqlx)
    }
}

fn push_id_list<'a>(qb: &mut QueryBuilder<'a, Sqlite>, ids: &'a [i64]) {
    let mut sep = qb.separated(", ");
    for &id in ids {
        sep.push_bind(id);
    }
}

fn push_time_window_filter<'a>(
    qb: &mut QueryBuilder<'a, Sqlite>,
    start_col: &str,
    end_col: &str,
    ts: &'a str,
) {
    // Half-open [start, end): start <= ts AND (end IS NULL OR end > ts).
    qb.push(" AND (");
    qb.push(start_col);
    qb.push(" IS NULL OR trim(");
    qb.push(start_col);
    qb.push(") = '' OR (CASE WHEN julianday(trim(");
    qb.push(start_col);
    qb.push(")) IS NOT NULL AND julianday(trim(");
    qb.push_bind(ts);
    qb.push(")) IS NOT NULL THEN julianday(trim(");
    qb.push(start_col);
    qb.push(")) <= julianday(trim(");
    qb.push_bind(ts);
    qb.push(")) ELSE trim(");
    qb.push(start_col);
    qb.push(") <= trim(");
    qb.push_bind(ts);
    qb.push(") END)) AND (");
    qb.push(end_col);
    qb.push(" IS NULL OR trim(");
    qb.push(end_col);
    qb.push(") = '' OR (CASE WHEN julianday(trim(");
    qb.push(end_col);
    qb.push(")) IS NOT NULL AND julianday(trim(");
    qb.push_bind(ts);
    qb.push(")) IS NOT NULL THEN julianday(trim(");
    qb.push(end_col);
    qb.push(")) > julianday(trim(");
    qb.push_bind(ts);
    qb.push(")) ELSE trim(");
    qb.push(end_col);
    qb.push(") > trim(");
    qb.push_bind(ts);
    qb.push(") END))");
}

async fn find_seed_ids(db: &SqlitePool, clean_names: &[String]) -> Result<Vec<i64>, sqlx::Error> {
    let mut qb = QueryBuilder::<Sqlite>::new("SELECT id FROM entity_nodes WHERE lower(name) IN (");
    {
        let mut sep = qb.separated(", ");
        for name in clean_names {
            sep.push_bind(name);
        }
    }
    qb.push(")");
    qb.build_query_scalar::<i64>().fetch_all(db).await
}

async fn ensure_entity_tx(
    tx: &mut sqlx::Transaction<'_, Sqlite>,
    name: &str,
    now_iso: &str,
) -> Result<i64, sqlx::Error> {
    if let Some(id) =
        sqlx::query_scalar::<_, i64>("SELECT id FROM entity_nodes WHERE lower(name) = lower(?)")
            .bind(name)
            .fetch_optional(&mut **tx)
            .await?
    {
        return Ok(id);
    }
    sqlx::query_scalar(
        "INSERT INTO entity_nodes (name, entity_type, description, properties_json, created_at, updated_at)
         VALUES (?, 'CONCEPT', '', '{}', ?, ?)
         RETURNING id",
    )
    .bind(name)
    .bind(now_iso)
    .bind(now_iso)
    .fetch_one(&mut **tx)
    .await
}

async fn fetch_entity_by_id(
    tx: &mut sqlx::Transaction<'_, Sqlite>,
    id: i64,
) -> Result<EntityNode, sqlx::Error> {
    let row = sqlx::query(
        "SELECT id, name, entity_type, description, properties_json, created_at, updated_at
         FROM entity_nodes WHERE id = ?",
    )
    .bind(id)
    .fetch_one(&mut **tx)
    .await?;
    entity_from_row(row)
}

async fn fetch_relation_by_id(
    tx: &mut sqlx::Transaction<'_, Sqlite>,
    id: i64,
) -> Result<TemporalRelation, sqlx::Error> {
    let statement = format!(
        "SELECT {RELATION_SELECT_COLUMNS}
         FROM entity_relations AS er
         JOIN entity_nodes AS src ON src.id = er.source_id
         JOIN entity_nodes AS tgt ON tgt.id = er.target_id
         WHERE er.id = ?"
    );
    let row = sqlx::query(&statement).bind(id).fetch_one(&mut **tx).await?;
    relation_from_row(row)
}

fn entity_from_row(row: sqlx::sqlite::SqliteRow) -> Result<EntityNode, sqlx::Error> {
    Ok(EntityNode {
        id: row.try_get("id")?,
        name: row.try_get("name")?,
        entity_type: row.try_get("entity_type")?,
        description: row.try_get("description")?,
        properties_json: row.try_get("properties_json")?,
        created_at: row.try_get("created_at")?,
        updated_at: row.try_get("updated_at")?,
    })
}

fn relation_from_row(row: sqlx::sqlite::SqliteRow) -> Result<TemporalRelation, sqlx::Error> {
    Ok(TemporalRelation {
        id: row.try_get("id")?,
        source_id: row.try_get("source_id")?,
        source_name: row.try_get("source_name")?,
        relation: row.try_get("relation")?,
        target_id: row.try_get("target_id")?,
        target_name: row.try_get("target_name")?,
        confidence: row.try_get("confidence")?,
        source: row.try_get("source")?,
        created_at: row.try_get("created_at")?,
        valid_from: row.try_get("valid_from")?,
        valid_to: row.try_get("valid_to")?,
        invalidated_at: row.try_get("invalidated_at")?,
        supersedes_id: row.try_get("supersedes_id")?,
        evidence_episode_id: row.try_get("evidence_episode_id")?,
    })
}

fn is_unique_constraint_err(err: &sqlx::Error) -> bool {
    match err {
        sqlx::Error::Database(db_err) => {
            db_err.is_unique_violation()
                || db_err
                    .code()
                    .is_some_and(|code| code == "2067" || code == "1555")
        }
        _ => false,
    }
}
