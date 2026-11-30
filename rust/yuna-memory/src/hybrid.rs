use std::collections::{BTreeMap, btree_map::Entry};
use std::path::Path;
use std::time::Duration;

use sqlx::sqlite::SqlitePoolOptions;
use sqlx::{Connection, QueryBuilder, Row, Sqlite, SqliteConnection, SqlitePool};

use crate::episodes::{self, EPISODE_COLUMNS, EPISODE_SCOPE, Episode, EpisodeScope};
use crate::read_only_options;

const RRF_K: f64 = 60.0;
const VECTOR_SCOPE: u32 = 400;
const MAX_DIMENSIONS: usize = 4096;

#[derive(Clone, Copy, Debug)]
pub struct QueryEmbedding<'a> {
    pub provider: &'a str,
    pub model: &'a str,
    pub version: &'a str,
    pub vector: &'a [f32],
    pub min_similarity: f64,
}

#[derive(Debug, PartialEq)]
pub struct HybridMatch {
    pub episode: Episode,
    pub bm25: Option<f64>,
    pub lexical_rrf: Option<f64>,
    pub cosine: Option<f64>,
    pub fusion_score: f64,
}

impl HybridMatch {
    fn new(episode: Episode) -> Self {
        Self {
            episode,
            bm25: None,
            lexical_rrf: None,
            cosine: None,
            fusion_score: 0.0,
        }
    }

    fn confidence_importance(&self) -> f64 {
        (self.episode.confidence + self.episode.importance) / 2.0
    }
}

pub struct HybridReader {
    db: SqlitePool,
}

impl HybridReader {
    /// Open a migrated episode database without creating or changing it.
    pub async fn open(path: &Path) -> Result<Self, sqlx::Error> {
        let db = SqlitePoolOptions::new()
            .max_connections(2)
            .acquire_timeout(Duration::from_secs(2))
            .connect_with(read_only_options(path))
            .await?;
        let mut connection = db.acquire().await?;
        episodes::search(
            &mut connection,
            "yuna_index_probe",
            EpisodeScope::default(),
            1,
        )
        .await?;
        drop(connection);
        Ok(Self { db })
    }

    pub async fn search(
        &self,
        query: &str,
        embedding: Option<QueryEmbedding<'_>>,
        scope: EpisodeScope<'_>,
        semantic_weight: f64,
        limit: u32,
    ) -> Result<Vec<HybridMatch>, sqlx::Error> {
        let mut connection = self.db.acquire().await?;
        search(
            &mut connection,
            query,
            embedding,
            scope,
            semantic_weight,
            limit,
        )
        .await
    }

    pub async fn close(&self) {
        self.db.close().await;
    }
}

/// Rank one SQLite snapshot of FTS5 and stored embeddings. The caller
/// supplies the query embedding from its existing provider. Passing None
/// keeps lexical recall available when no embedding could be obtained.
pub async fn search(
    db: &mut SqliteConnection,
    query: &str,
    embedding: Option<QueryEmbedding<'_>>,
    scope: EpisodeScope<'_>,
    semantic_weight: f64,
    limit: u32,
) -> Result<Vec<HybridMatch>, sqlx::Error> {
    if limit == 0 {
        return Ok(Vec::new());
    }
    let limit = limit.min(50);
    let weight = if semantic_weight.is_finite() {
        semantic_weight.clamp(0.0, 1.0)
    } else {
        0.5
    };
    let mut snapshot = db.begin().await?;
    let lexical = episodes::search(&mut snapshot, query, scope, limit * 2).await?;
    let semantic = match embedding {
        Some(embedding) => rank_vectors(&mut snapshot, embedding, scope, limit * 2).await?,
        None => Vec::new(),
    };
    let (lexical_weight, semantic_weight) = match (lexical.is_empty(), semantic.is_empty()) {
        (false, false) => (1.0 - weight, weight),
        (false, true) => (1.0, 0.0),
        _ => (0.0, 1.0),
    };

    let mut fused = BTreeMap::new();
    for (index, hit) in lexical.into_iter().enumerate() {
        let mut result = HybridMatch::new(hit.episode);
        result.bm25 = Some(hit.bm25);
        let lexical_rrf = 1.0 / (RRF_K + index as f64 + 1.0);
        result.lexical_rrf = Some(lexical_rrf);
        result.fusion_score = lexical_weight * lexical_rrf;
        fused.insert(result.episode.id, result);
    }
    // Score vectors first and hydrate only ranked hits absent from the
    // lexical results. Both reads see the same SQLite snapshot.
    let mut episodes = load_semantic_episodes(
        &mut snapshot,
        semantic
            .iter()
            .map(|(id, _)| *id)
            .filter(|id| !fused.contains_key(id)),
    )
    .await?;
    snapshot.commit().await?;
    for (index, (id, cosine)) in semantic.into_iter().enumerate() {
        let result = match fused.entry(id) {
            Entry::Occupied(entry) => entry.into_mut(),
            Entry::Vacant(entry) => {
                let episode = episodes.remove(&id).ok_or(sqlx::Error::RowNotFound)?;
                entry.insert(HybridMatch::new(episode))
            }
        };
        result.cosine = Some(cosine);
        result.fusion_score += semantic_weight / (RRF_K + index as f64 + 1.0);
    }
    let mut matches: Vec<_> = fused.into_values().collect();
    matches.sort_by(|left, right| {
        right
            .fusion_score
            .total_cmp(&left.fusion_score)
            .then_with(|| {
                right
                    .confidence_importance()
                    .total_cmp(&left.confidence_importance())
            })
            .then_with(|| right.episode.occurred_at.cmp(&left.episode.occurred_at))
            .then_with(|| right.episode.id.cmp(&left.episode.id))
    });
    matches.truncate(limit as usize);
    Ok(matches)
}

async fn load_semantic_episodes(
    db: &mut SqliteConnection,
    ids: impl Iterator<Item = i64>,
) -> Result<BTreeMap<i64, Episode>, sqlx::Error> {
    let mut ids = ids.peekable();
    if ids.peek().is_none() {
        return Ok(BTreeMap::new());
    }
    let mut query = QueryBuilder::<Sqlite>::new(format!(
        "SELECT {EPISODE_COLUMNS} FROM main.episodic_memories AS e WHERE e.id IN ("
    ));
    let mut parameters = query.separated(", ");
    for id in ids {
        parameters.push_bind(id);
    }
    parameters.push_unseparated(")");
    let rows = query.build().fetch_all(db).await?;
    rows.iter()
        .map(|row| Episode::from_row(row).map(|episode| (episode.id, episode)))
        .collect()
}

async fn rank_vectors(
    db: &mut SqliteConnection,
    query: QueryEmbedding<'_>,
    scope: EpisodeScope<'_>,
    limit: u32,
) -> Result<Vec<(i64, f64)>, sqlx::Error> {
    if query.vector.len() > MAX_DIMENSIONS || !query.min_similarity.is_finite() {
        return Ok(Vec::new());
    }
    let Some(query_norm) = norm(query.vector.iter().copied()) else {
        return Ok(Vec::new());
    };
    let has_vectors: bool = sqlx::query_scalar(
        "SELECT EXISTS(SELECT 1 FROM main.sqlite_schema WHERE name = 'semantic_vectors' AND type = 'table')",
    )
    .fetch_one(&mut *db)
    .await?;
    if !has_vectors {
        return Ok(Vec::new());
    }

    let statement = format!(
        "SELECT v.vector, e.id
         FROM main.semantic_vectors AS v
         JOIN main.episodic_memories AS e ON e.id = v.memory_id
         WHERE v.provider = ? AND v.model = ? AND v.version = ?
           AND v.dimensions = ? AND typeof(v.vector) = 'blob' AND length(v.vector) = ?
           AND {EPISODE_SCOPE}
         ORDER BY v.memory_id DESC
         LIMIT ?",
    );
    let rows = sqlx::query(&statement)
        .bind(query.provider)
        .bind(query.model)
        .bind(query.version)
        .bind(query.vector.len() as i64)
        .bind(std::mem::size_of_val(query.vector) as i64)
        .bind(scope.category)
        .bind(scope.category)
        .bind(scope.as_of)
        .bind(scope.as_of)
        .bind(scope.candidate_limit.unwrap_or(VECTOR_SCOPE))
        .fetch_all(db)
        .await?;

    let mut ranked = Vec::new();
    for row in rows {
        let raw: &[u8] = row.try_get("vector")?;
        if let Some(similarity) = vector_cosine(raw, query.vector, query_norm)
            && similarity >= query.min_similarity
        {
            ranked.push((row.try_get("id")?, similarity));
        }
    }
    ranked.sort_by(|left: &(i64, f64), right| {
        right
            .1
            .total_cmp(&left.1)
            .then_with(|| right.0.cmp(&left.0))
    });
    ranked.truncate(limit as usize);
    Ok(ranked)
}

fn norm(values: impl Iterator<Item = f32>) -> Option<f64> {
    let len_squared: f64 = values.map(|value| f64::from(value).powi(2)).sum();
    (len_squared.is_finite() && len_squared > 0.0).then(|| len_squared.sqrt())
}

fn vector_cosine(stored: &[u8], query: &[f32], query_norm: f64) -> Option<f64> {
    let values = stored
        .as_chunks::<4>()
        .0
        .iter()
        .copied()
        .map(f32::from_le_bytes);
    let stored_norm = norm(values.clone())?;
    let dot: f64 = values
        .zip(query)
        .map(|(left, right)| f64::from(left) * f64::from(*right))
        .sum();
    Some((dot / (stored_norm * query_norm)).clamp(-1.0, 1.0))
}
