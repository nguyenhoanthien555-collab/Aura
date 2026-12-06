use std::path::PathBuf;

use pyo3::{
    exceptions::{PyRuntimeError, PyValueError},
    prelude::*,
    types::PyDict,
};
use tokio::runtime::{Builder, Runtime};

use crate::core_blocks::{CoreBlock, CoreMemoryError, CoreMemoryStore};
use crate::diary::{
    DailyDigest, DiaryEntry, DiaryEntryInput, DiaryError, DiaryStore, GoalSeed, GoalSeedInput,
};
use crate::episodes::EpisodeScope;
use crate::graph::{GraphError, SubgraphTriple, TemporalGraphStore, UpsertRelationInput};
use crate::hybrid::{self, HybridMatch, QueryEmbedding};

fn build_runtime(name: &str) -> PyResult<Runtime> {
    Builder::new_multi_thread()
        .worker_threads(1)
        .thread_name(name)
        .enable_all()
        .build()
        .map_err(|_| PyRuntimeError::new_err("native memory runtime unavailable"))
}

#[derive(FromPyObject)]
#[pyo3(from_item_all)]
struct Embedding {
    provider: String,
    model: String,
    version: String,
    vector: Vec<f32>,
    min_similarity: f64,
}

#[pyclass(frozen, module = "yuna_memory_rs._native")]
struct HybridReader {
    reader: hybrid::HybridReader,
    runtime: Runtime,
    candidate_limit: u32,
}

#[pymethods]
impl HybridReader {
    #[new]
    fn new(py: Python<'_>, path: PathBuf, candidate_limit: u32) -> PyResult<Self> {
        py.detach(move || {
            let runtime = build_runtime("yuna-memory-sqlx")?;
            let reader = runtime
                .block_on(hybrid::HybridReader::open(&path))
                .map_err(|_| PyRuntimeError::new_err("native episodic index unavailable"))?;
            Ok(Self {
                reader,
                runtime,
                candidate_limit,
            })
        })
    }

    #[pyo3(signature = (query, as_of, limit, *, embedding=None, weight=0.5))]
    fn search<'py>(
        &self,
        py: Python<'py>,
        query: &str,
        as_of: &str,
        limit: u32,
        embedding: Option<Embedding>,
        weight: f64,
    ) -> PyResult<Vec<Bound<'py, PyDict>>> {
        let results = py
            .detach(|| {
                let embedding = embedding.as_ref().map(|embedding| QueryEmbedding {
                    provider: &embedding.provider,
                    model: &embedding.model,
                    version: &embedding.version,
                    vector: &embedding.vector,
                    min_similarity: embedding.min_similarity,
                });
                self.runtime.block_on(self.reader.search(
                    query,
                    embedding,
                    EpisodeScope {
                        category: None,
                        as_of: Some(as_of),
                        candidate_limit: Some(self.candidate_limit),
                    },
                    weight,
                    limit,
                ))
            })
            .map_err(|_| PyRuntimeError::new_err("native episodic query failed"))?;
        results
            .into_iter()
            .map(|result| to_dict(py, result))
            .collect()
    }

    fn close(&self, py: Python<'_>) {
        py.detach(|| self.runtime.block_on(self.reader.close()));
    }
}

fn to_dict<'py>(py: Python<'py>, result: HybridMatch) -> PyResult<Bound<'py, PyDict>> {
    let row = PyDict::new(py);
    let episode = result.episode;
    row.set_item("memory_id", episode.id)?;
    row.set_item("content", episode.content)?;
    row.set_item("category", episode.category)?;
    row.set_item("source", episode.source)?;
    row.set_item("occurred_at", episode.occurred_at)?;
    row.set_item("created_at", episode.created_at)?;
    row.set_item("importance", episode.importance)?;
    row.set_item("confidence", episode.confidence)?;
    row.set_item("lexical_score", result.lexical_rrf)?;
    row.set_item("semantic_score", result.cosine)?;
    row.set_item("final_score", result.fusion_score)?;
    Ok(row)
}

#[pyclass(frozen, module = "yuna_memory_rs._native", name = "TemporalGraphStore")]
struct PyTemporalGraphStore {
    store: TemporalGraphStore,
    runtime: Runtime,
}

#[pymethods]
impl PyTemporalGraphStore {
    #[new]
    fn new(py: Python<'_>, path: PathBuf) -> PyResult<Self> {
        py.detach(move || {
            let runtime = build_runtime("yuna-memory-graph")?;
            let store = runtime
                .block_on(TemporalGraphStore::open(&path))
                .map_err(graph_err_to_py)?;
            Ok(Self { store, runtime })
        })
    }

    #[pyo3(signature = (source_name, relation, target_name, valid_from, *, confidence=1.0, source="user", evidence_episode_id=None, supersede_contradictions=true))]
    #[allow(clippy::too_many_arguments)]
    fn upsert_temporal_relation<'py>(
        &self,
        py: Python<'py>,
        source_name: &str,
        relation: &str,
        target_name: &str,
        valid_from: &str,
        confidence: f64,
        source: &str,
        evidence_episode_id: Option<i64>,
        supersede_contradictions: bool,
    ) -> PyResult<Bound<'py, PyDict>> {
        let outcome = py
            .detach(|| {
                self.runtime.block_on(self.store.upsert_temporal_relation(
                    UpsertRelationInput {
                        source_name,
                        relation,
                        target_name,
                        confidence,
                        source,
                        valid_from,
                        evidence_episode_id,
                        supersede_contradictions,
                    },
                ))
            })
            .map_err(graph_err_to_py)?;
        let out = PyDict::new(py);
        out.set_item("id", outcome.relation.id)?;
        out.set_item("source", outcome.relation.source_name)?;
        out.set_item("relation", outcome.relation.relation)?;
        out.set_item("target", outcome.relation.target_name)?;
        out.set_item("confidence", outcome.relation.confidence)?;
        out.set_item("valid_from", outcome.relation.valid_from)?;
        out.set_item("valid_to", outcome.relation.valid_to)?;
        out.set_item("invalidated_at", outcome.relation.invalidated_at)?;
        out.set_item("supersedes_id", outcome.relation.supersedes_id)?;
        out.set_item("evidence_episode_id", outcome.relation.evidence_episode_id)?;
        out.set_item("invalidated_ids", outcome.invalidated_ids)?;
        out.set_item("created_new", outcome.created_new)?;
        Ok(out)
    }

    #[pyo3(signature = (entity_names, limit=15))]
    fn query_active_subgraph<'py>(
        &self,
        py: Python<'py>,
        entity_names: Vec<String>,
        limit: u32,
    ) -> PyResult<Vec<Bound<'py, PyDict>>> {
        let refs: Vec<&str> = entity_names.iter().map(String::as_str).collect();
        let triples = py
            .detach(|| {
                self.runtime
                    .block_on(self.store.query_active_subgraph(&refs, limit))
            })
            .map_err(graph_err_to_py)?;
        triples.into_iter().map(|t| triple_to_dict(py, t)).collect()
    }

    #[pyo3(signature = (entity_names, as_of_iso, limit=15))]
    fn query_subgraph_at<'py>(
        &self,
        py: Python<'py>,
        entity_names: Vec<String>,
        as_of_iso: &str,
        limit: u32,
    ) -> PyResult<Vec<Bound<'py, PyDict>>> {
        let refs: Vec<&str> = entity_names.iter().map(String::as_str).collect();
        let triples = py
            .detach(|| {
                self.runtime
                    .block_on(self.store.query_subgraph_at(&refs, as_of_iso, limit))
            })
            .map_err(graph_err_to_py)?;
        triples.into_iter().map(|t| triple_to_dict(py, t)).collect()
    }

    fn close(&self, py: Python<'_>) {
        py.detach(|| self.runtime.block_on(self.store.close()));
    }
}

#[pyclass(frozen, module = "yuna_memory_rs._native", name = "CoreMemoryStore")]
struct PyCoreMemoryStore {
    store: CoreMemoryStore,
    runtime: Runtime,
}

#[pymethods]
impl PyCoreMemoryStore {
    #[new]
    fn new(py: Python<'_>, path: PathBuf) -> PyResult<Self> {
        py.detach(move || {
            let runtime = build_runtime("yuna-memory-core")?;
            let store = runtime
                .block_on(CoreMemoryStore::open(&path))
                .map_err(core_err_to_py)?;
            Ok(Self { store, runtime })
        })
    }

    fn get_block<'py>(&self, py: Python<'py>, label: &str) -> PyResult<Option<Bound<'py, PyDict>>> {
        let block = py
            .detach(|| self.runtime.block_on(self.store.get_block(label)))
            .map_err(core_err_to_py)?;
        block.map(|b| block_to_dict(py, b)).transpose()
    }

    fn list_blocks<'py>(&self, py: Python<'py>) -> PyResult<Vec<Bound<'py, PyDict>>> {
        let blocks = py
            .detach(|| self.runtime.block_on(self.store.list_blocks()))
            .map_err(core_err_to_py)?;
        blocks.into_iter().map(|b| block_to_dict(py, b)).collect()
    }

    fn append<'py>(
        &self,
        py: Python<'py>,
        label: &str,
        addition: &str,
        updated_at: &str,
    ) -> PyResult<Bound<'py, PyDict>> {
        let block = py
            .detach(|| {
                self.runtime
                    .block_on(self.store.append(label, addition, updated_at))
            })
            .map_err(core_err_to_py)?;
        block_to_dict(py, block)
    }

    fn replace<'py>(
        &self,
        py: Python<'py>,
        label: &str,
        old_text: &str,
        new_text: &str,
        updated_at: &str,
    ) -> PyResult<Bound<'py, PyDict>> {
        let block = py
            .detach(|| {
                self.runtime
                    .block_on(self.store.replace(label, old_text, new_text, updated_at))
            })
            .map_err(core_err_to_py)?;
        block_to_dict(py, block)
    }

    fn render_for_prompt(&self, py: Python<'_>) -> PyResult<String> {
        py.detach(|| self.runtime.block_on(self.store.render_for_prompt()))
            .map_err(core_err_to_py)
    }

    fn close(&self, py: Python<'_>) {
        py.detach(|| self.runtime.block_on(self.store.close()));
    }
}

#[pyclass(frozen, module = "yuna_memory_rs._native", name = "DiaryStore")]
struct PyDiaryStore {
    store: DiaryStore,
    runtime: Runtime,
}

#[pymethods]
impl PyDiaryStore {
    #[new]
    fn new(py: Python<'_>, path: PathBuf) -> PyResult<Self> {
        py.detach(move || {
            let runtime = build_runtime("yuna-memory-diary")?;
            let store = runtime
                .block_on(DiaryStore::open(&path))
                .map_err(diary_err_to_py)?;
            Ok(Self { store, runtime })
        })
    }

    #[pyo3(signature = (entry_date, reflection, created_at, *, mood="neutral", title="", highlights=Vec::new(), friction="", tags=Vec::new(), source="inner_mind"))]
    #[allow(clippy::too_many_arguments)]
    fn record_entry<'py>(
        &self,
        py: Python<'py>,
        entry_date: &str,
        reflection: &str,
        created_at: &str,
        mood: &str,
        title: &str,
        highlights: Vec<String>,
        friction: &str,
        tags: Vec<String>,
        source: &str,
    ) -> PyResult<Bound<'py, PyDict>> {
        let h_refs: Vec<&str> = highlights.iter().map(String::as_str).collect();
        let t_refs: Vec<&str> = tags.iter().map(String::as_str).collect();
        let entry = py
            .detach(|| {
                self.runtime.block_on(self.store.record_entry(DiaryEntryInput {
                    entry_date,
                    mood,
                    title,
                    reflection,
                    highlights: &h_refs,
                    friction,
                    tags: &t_refs,
                    source,
                    created_at,
                }))
            })
            .map_err(diary_err_to_py)?;
        diary_entry_to_dict(py, entry)
    }

    fn synthesize_daily_digest<'py>(
        &self,
        py: Python<'py>,
        digest_date: &str,
        now_iso: &str,
    ) -> PyResult<Bound<'py, PyDict>> {
        let outcome = py
            .detach(|| {
                self.runtime
                    .block_on(self.store.synthesize_daily_digest(digest_date, now_iso))
            })
            .map_err(diary_err_to_py)?;
        let dict = PyDict::new(py);
        dict.set_item("digest", digest_to_dict(py, outcome.digest)?)?;
        let seeds: Vec<Bound<'py, PyDict>> = outcome
            .extracted_seeds
            .into_iter()
            .map(|s| goal_seed_to_dict(py, s))
            .collect::<PyResult<_>>()?;
        dict.set_item("extracted_seeds", seeds)?;
        dict.set_item("unchanged", outcome.unchanged)?;
        Ok(dict)
    }

    #[pyo3(signature = (seed_id, title, created_at, *, diary_entry_id=None, digest_date=None, rationale="", suggested_next_action="", priority=50))]
    #[allow(clippy::too_many_arguments)]
    fn record_goal_seed<'py>(
        &self,
        py: Python<'py>,
        seed_id: &str,
        title: &str,
        created_at: &str,
        diary_entry_id: Option<i64>,
        digest_date: Option<&str>,
        rationale: &str,
        suggested_next_action: &str,
        priority: i32,
    ) -> PyResult<Bound<'py, PyDict>> {
        let seed = py
            .detach(|| {
                self.runtime.block_on(self.store.record_goal_seed(GoalSeedInput {
                    seed_id,
                    diary_entry_id,
                    digest_date,
                    title,
                    rationale,
                    suggested_next_action,
                    priority,
                    created_at,
                }))
            })
            .map_err(diary_err_to_py)?;
        goal_seed_to_dict(py, seed)
    }

    #[pyo3(signature = (limit=20))]
    fn list_pending_goal_seeds<'py>(
        &self,
        py: Python<'py>,
        limit: u32,
    ) -> PyResult<Vec<Bound<'py, PyDict>>> {
        let seeds = py
            .detach(|| self.runtime.block_on(self.store.list_pending_goal_seeds(limit)))
            .map_err(diary_err_to_py)?;
        seeds.into_iter().map(|s| goal_seed_to_dict(py, s)).collect()
    }

    fn mark_goal_seed_adopted(
        &self,
        py: Python<'_>,
        seed_id: &str,
        adopted_goal_id: &str,
        updated_at: &str,
    ) -> PyResult<bool> {
        py.detach(|| {
            self.runtime.block_on(self.store.mark_goal_seed_adopted(
                seed_id,
                adopted_goal_id,
                updated_at,
            ))
        })
        .map_err(diary_err_to_py)
    }

    fn close(&self, py: Python<'_>) {
        py.detach(|| self.runtime.block_on(self.store.close()));
    }
}

fn triple_to_dict<'py>(py: Python<'py>, t: SubgraphTriple) -> PyResult<Bound<'py, PyDict>> {
    let row = PyDict::new(py);
    row.set_item("id", t.id)?;
    row.set_item("source", t.source)?;
    row.set_item("relation", t.relation)?;
    row.set_item("target", t.target)?;
    row.set_item("confidence", t.confidence)?;
    row.set_item("valid_from", t.valid_from)?;
    row.set_item("valid_to", t.valid_to)?;
    row.set_item("invalidated_at", t.invalidated_at)?;
    row.set_item("supersedes_id", t.supersedes_id)?;
    row.set_item("evidence_episode_id", t.evidence_episode_id)?;
    Ok(row)
}

fn block_to_dict<'py>(py: Python<'py>, b: CoreBlock) -> PyResult<Bound<'py, PyDict>> {
    let row = PyDict::new(py);
    row.set_item("label", b.label)?;
    row.set_item("description", b.description)?;
    row.set_item("content", b.content)?;
    row.set_item("char_limit", b.char_limit)?;
    row.set_item("char_count", b.char_count)?;
    row.set_item("updated_at", b.updated_at)?;
    Ok(row)
}

fn diary_entry_to_dict<'py>(py: Python<'py>, e: DiaryEntry) -> PyResult<Bound<'py, PyDict>> {
    let row = PyDict::new(py);
    row.set_item("id", e.id)?;
    row.set_item("entry_date", e.entry_date)?;
    row.set_item("mood", e.mood)?;
    row.set_item("title", e.title)?;
    row.set_item("reflection", e.reflection)?;
    row.set_item("highlights", e.highlights)?;
    row.set_item("friction", e.friction)?;
    row.set_item("tags", e.tags)?;
    row.set_item("source", e.source)?;
    row.set_item("created_at", e.created_at)?;
    Ok(row)
}

fn digest_to_dict<'py>(py: Python<'py>, d: DailyDigest) -> PyResult<Bound<'py, PyDict>> {
    let row = PyDict::new(py);
    row.set_item("digest_date", d.digest_date)?;
    row.set_item("summary", d.summary)?;
    row.set_item("entry_count", d.entry_count)?;
    row.set_item("dominant_mood", d.dominant_mood)?;
    row.set_item("source_entry_ids", d.source_entry_ids)?;
    row.set_item("fingerprint", d.fingerprint)?;
    row.set_item("created_at", d.created_at)?;
    row.set_item("updated_at", d.updated_at)?;
    Ok(row)
}

fn goal_seed_to_dict<'py>(py: Python<'py>, s: GoalSeed) -> PyResult<Bound<'py, PyDict>> {
    let row = PyDict::new(py);
    row.set_item("seed_id", s.seed_id)?;
    row.set_item("diary_entry_id", s.diary_entry_id)?;
    row.set_item("digest_date", s.digest_date)?;
    row.set_item("title", s.title)?;
    row.set_item("rationale", s.rationale)?;
    row.set_item("suggested_next_action", s.suggested_next_action)?;
    row.set_item("priority", s.priority)?;
    row.set_item("status", s.status.as_str())?;
    row.set_item("adopted_goal_id", s.adopted_goal_id)?;
    row.set_item("created_at", s.created_at)?;
    row.set_item("updated_at", s.updated_at)?;
    Ok(row)
}

fn graph_err_to_py(err: GraphError) -> PyErr {
    match err {
        GraphError::InvalidInput(_) | GraphError::SecretRejected(_) => {
            PyValueError::new_err(err.to_string())
        }
        GraphError::Sqlx(_) => PyRuntimeError::new_err(err.to_string()),
    }
}

fn core_err_to_py(err: CoreMemoryError) -> PyErr {
    match err {
        CoreMemoryError::Sqlx(_) => PyRuntimeError::new_err(err.to_string()),
        _ => PyValueError::new_err(err.to_string()),
    }
}

fn diary_err_to_py(err: DiaryError) -> PyErr {
    match err {
        DiaryError::Sqlx(_) => PyRuntimeError::new_err(err.to_string()),
        _ => PyValueError::new_err(err.to_string()),
    }
}

#[pymodule]
#[pyo3(name = "_native")]
fn native(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<HybridReader>()?;
    module.add_class::<PyTemporalGraphStore>()?;
    module.add_class::<PyCoreMemoryStore>()?;
    module.add_class::<PyDiaryStore>()?;
    Ok(())
}
