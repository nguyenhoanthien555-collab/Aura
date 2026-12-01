use std::path::PathBuf;

use pyo3::{exceptions::PyRuntimeError, prelude::*, types::PyDict};
use tokio::runtime::{Builder, Runtime};

use crate::episodes::EpisodeScope;
use crate::hybrid::{self, HybridMatch, QueryEmbedding};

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
            let runtime = Builder::new_multi_thread()
                .worker_threads(1)
                .thread_name("yuna-memory-sqlx")
                .enable_all()
                .build()
                .map_err(|_| PyRuntimeError::new_err("native memory runtime unavailable"))?;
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

#[pymodule]
#[pyo3(name = "_native")]
fn native(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<HybridReader>()
}
