//! The Rust port of `memory/semantic.py`.
//!
//! Replace each `unimplemented!` with the port of the source function. Return `Err` where
//! the source throws or raises: the caller gets an error there too. After changing a
//! signature, run `rust-anything refresh` to regenerate the bindings. `rust-anything diff` checks
//! behavior against what the source recorded.

#![forbid(unsafe_code)]

use serde_json::json;
use std::cmp::Ordering;
use std::collections::BinaryHeap;

/// Port of `cosine` (`memory/semantic.py:130`).
pub fn cosine(left: Vec<f64>, right: Vec<f64>) -> Result<f64, String> {
    if left.len() != right.len() || left.is_empty() {
        return Ok(0.0);
    }

    let mut dot: f64 = 0.0;
    let mut sum_sq_left: f64 = 0.0;
    let mut sum_sq_right: f64 = 0.0;

    for (a, b) in left.iter().zip(right.iter()) {
        dot += a * b;
        sum_sq_left += a * a;
        sum_sq_right += b * b;
    }

    let norm_left = sum_sq_left.sqrt();
    let norm_right = sum_sq_right.sqrt();

    if norm_left == 0.0 || norm_right == 0.0 {
        return Ok(0.0);
    }

    Ok(dot / (norm_left * norm_right))
}

/// Port of `encode_vector` (`memory/semantic.py:152`).
pub fn encode_vector(vector: Vec<f64>) -> Result<serde_json::Value, String> {
    let mut bytes = Vec::with_capacity(vector.len() * 4);
    for val in vector {
        let f = val as f32;
        bytes.extend_from_slice(&f.to_le_bytes());
    }
    Ok(json!({ "$bytes": bytes }))
}

/// Port of `decode_vector` (`memory/semantic.py:158`).
pub fn decode_vector(blob: serde_json::Value) -> Result<Vec<f64>, String> {
    let bytes = match blob {
        serde_json::Value::Null => {
            return Err("TypeError: a bytes-like object is required, not 'NoneType'".to_string());
        }
        serde_json::Value::Bool(_) => {
            return Err("TypeError: a bytes-like object is required, not 'bool'".to_string());
        }
        serde_json::Value::Number(_) => {
            return Err("TypeError: a bytes-like object is required, not 'int'".to_string());
        }
        serde_json::Value::Array(_) => {
            return Err("TypeError: a bytes-like object is required, not 'list'".to_string());
        }
        serde_json::Value::String(_) => {
            return Err("TypeError: a bytes-like object is required, not 'str'".to_string());
        }
        serde_json::Value::Object(ref map) => {
            if let Some(arr) = map.get("$bytes").and_then(|v| v.as_array()) {
                arr.iter()
                    .filter_map(|v| v.as_u64().map(|b| b as u8))
                    .collect::<Vec<u8>>()
            } else {
                return Err("TypeError: a bytes-like object is required, not 'dict'".to_string());
            }
        }
    };

    if bytes.len() % 4 != 0 {
        return Err("ValueError: bytes length not a multiple of item size".to_string());
    }

    let (chunks, _) = bytes.as_chunks::<4>();
    let mut result = Vec::with_capacity(chunks.len());
    for chunk in chunks {
        let f = f32::from_le_bytes(*chunk);
        result.push(f as f64);
    }

    Ok(result)
}

/// Helper: computes the L2 norm of an f32 vector using 8-way SIMD unrolling.
#[inline]
fn compute_norm_simd(vec: &[f32]) -> f32 {
    let (chunks, rem) = vec.as_chunks::<8>();

    let mut sum0 = 0.0f32;
    let mut sum1 = 0.0f32;
    let mut sum2 = 0.0f32;
    let mut sum3 = 0.0f32;
    let mut sum4 = 0.0f32;
    let mut sum5 = 0.0f32;
    let mut sum6 = 0.0f32;
    let mut sum7 = 0.0f32;

    for c in chunks {
        sum0 += c[0] * c[0];
        sum1 += c[1] * c[1];
        sum2 += c[2] * c[2];
        sum3 += c[3] * c[3];
        sum4 += c[4] * c[4];
        sum5 += c[5] * c[5];
        sum6 += c[6] * c[6];
        sum7 += c[7] * c[7];
    }

    let mut sum = (sum0 + sum1) + (sum2 + sum3) + (sum4 + sum5) + (sum6 + sum7);
    for &v in rem {
        sum += v * v;
    }

    sum.sqrt()
}

/// Helper: computes cosine similarity between query and candidate using 8-way SIMD unrolling.
#[inline]
fn cosine_similarity_simd(query: &[f32], candidate: &[f32], query_norm: f32) -> f32 {
    if query.len() != candidate.len() || query.is_empty() || query_norm <= 0.0 {
        return 0.0;
    }

    let (q_chunks, q_rem) = query.as_chunks::<8>();
    let (c_chunks, c_rem) = candidate.as_chunks::<8>();

    let mut dot0 = 0.0f32;
    let mut dot1 = 0.0f32;
    let mut dot2 = 0.0f32;
    let mut dot3 = 0.0f32;
    let mut dot4 = 0.0f32;
    let mut dot5 = 0.0f32;
    let mut dot6 = 0.0f32;
    let mut dot7 = 0.0f32;

    let mut norm_c0 = 0.0f32;
    let mut norm_c1 = 0.0f32;
    let mut norm_c2 = 0.0f32;
    let mut norm_c3 = 0.0f32;
    let mut norm_c4 = 0.0f32;
    let mut norm_c5 = 0.0f32;
    let mut norm_c6 = 0.0f32;
    let mut norm_c7 = 0.0f32;

    for (q, c) in q_chunks.iter().zip(c_chunks.iter()) {
        dot0 += q[0] * c[0];
        dot1 += q[1] * c[1];
        dot2 += q[2] * c[2];
        dot3 += q[3] * c[3];
        dot4 += q[4] * c[4];
        dot5 += q[5] * c[5];
        dot6 += q[6] * c[6];
        dot7 += q[7] * c[7];

        norm_c0 += c[0] * c[0];
        norm_c1 += c[1] * c[1];
        norm_c2 += c[2] * c[2];
        norm_c3 += c[3] * c[3];
        norm_c4 += c[4] * c[4];
        norm_c5 += c[5] * c[5];
        norm_c6 += c[6] * c[6];
        norm_c7 += c[7] * c[7];
    }

    let mut dot = (dot0 + dot1) + (dot2 + dot3) + (dot4 + dot5) + (dot6 + dot7);
    let mut norm_c =
        (norm_c0 + norm_c1) + (norm_c2 + norm_c3) + (norm_c4 + norm_c5) + (norm_c6 + norm_c7);

    for (&q, &c) in q_rem.iter().zip(c_rem.iter()) {
        dot += q * c;
        norm_c += c * c;
    }

    let cand_norm = norm_c.sqrt();
    if cand_norm <= 0.0 {
        return 0.0;
    }

    let denom = query_norm * cand_norm;
    if denom == 0.0 {
        0.0
    } else {
        (dot / denom).clamp(-1.0, 1.0)
    }
}

#[derive(Copy, Clone, Debug, PartialEq)]
struct HeapEntry {
    similarity: f32,
    index: usize,
}

impl Eq for HeapEntry {}

// BinaryHeap is a MAX-heap. Invert comparison so BinaryHeap::peek() returns the minimum.
impl Ord for HeapEntry {
    fn cmp(&self, other: &Self) -> Ordering {
        other
            .similarity
            .partial_cmp(&self.similarity)
            .unwrap_or(Ordering::Equal)
            .then_with(|| other.index.cmp(&self.index))
    }
}

impl PartialOrd for HeapEntry {
    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}

/// Native Top-K KNN Search using SIMD-aligned cosine similarity and a min-heap.
/// Returns a vector of (candidate_index, similarity) sorted descending by similarity.
pub fn search_knn(query: &[f32], candidates: &[Vec<f32>], k: usize) -> Vec<(usize, f32)> {
    if k == 0 || candidates.is_empty() || query.is_empty() {
        return Vec::new();
    }

    let query_norm = compute_norm_simd(query);
    if query_norm <= 0.0 {
        let count = k.min(candidates.len());
        return (0..count).map(|i| (i, 0.0f32)).collect();
    }

    let mut heap: BinaryHeap<HeapEntry> = BinaryHeap::with_capacity(k);

    for (i, candidate) in candidates.iter().enumerate() {
        let sim = cosine_similarity_simd(query, candidate, query_norm);
        if heap.len() < k {
            heap.push(HeapEntry {
                similarity: sim,
                index: i,
            });
        } else if heap
            .peek()
            .is_some_and(|min_entry| sim > min_entry.similarity)
        {
            heap.pop();
            heap.push(HeapEntry {
                similarity: sim,
                index: i,
            });
        }
    }

    let mut results: Vec<(usize, f32)> = heap
        .into_iter()
        .map(|entry| (entry.index, entry.similarity))
        .collect();

    results.sort_by(|a, b| {
        b.1.partial_cmp(&a.1)
            .unwrap_or(Ordering::Equal)
            .then_with(|| a.0.cmp(&b.0))
    });

    results
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_cosine() {
        assert_eq!(cosine(vec![], vec![]).unwrap(), 0.0);
        assert_eq!(cosine(vec![1.0], vec![1.0, 2.0]).unwrap(), 0.0);

        // Identical vectors
        let v1 = vec![1.0, 2.0, 3.0];
        let c = cosine(v1.clone(), v1).unwrap();
        assert!((c - 1.0).abs() < 1e-9);

        // Orthogonal
        let c_ortho = cosine(vec![1.0, 0.0], vec![0.0, 1.0]).unwrap();
        assert_eq!(c_ortho, 0.0);
    }

    #[test]
    fn test_encode_decode_roundtrip() {
        let original = vec![1.5, -2.5, 0.0, 42.125];
        let encoded = encode_vector(original.clone()).unwrap();
        let decoded = decode_vector(encoded).unwrap();
        assert_eq!(original, decoded);
    }

    #[test]
    fn test_decode_vector_errors() {
        assert!(decode_vector(json!(null)).is_err());
        assert!(decode_vector(json!(true)).is_err());
        assert!(decode_vector(json!(0)).is_err());
        assert!(decode_vector(json!(["a"])).is_err());
        assert!(decode_vector(json!("str")).is_err());
        assert!(decode_vector(json!({"a": "b"})).is_err());
    }

    #[test]
    fn test_search_knn_empty() {
        assert_eq!(search_knn(&[], &[vec![1.0, 2.0]], 5), vec![]);
        assert_eq!(search_knn(&[1.0, 2.0], &[], 5), vec![]);
        assert_eq!(search_knn(&[1.0, 2.0], &[vec![1.0, 2.0]], 0), vec![]);
    }

    #[test]
    fn test_search_knn_basic() {
        let query = vec![1.0f32, 0.0f32];
        let frac = std::f32::consts::FRAC_1_SQRT_2;
        let candidates = vec![
            vec![0.0f32, 1.0f32],  // idx 0: ortho, sim = 0.0
            vec![1.0f32, 0.0f32],  // idx 1: exact, sim = 1.0
            vec![frac, frac],      // idx 2: 45 deg, sim ~ 0.7071
            vec![-1.0f32, 0.0f32], // idx 3: opposite, sim = -1.0
        ];

        let top2 = search_knn(&query, &candidates, 2);
        assert_eq!(top2.len(), 2);
        assert_eq!(top2[0].0, 1); // candidate 1 is highest
        assert!((top2[0].1 - 1.0).abs() < 1e-5);
        assert_eq!(top2[1].0, 2); // candidate 2 is next
        assert!((top2[1].1 - frac).abs() < 1e-5);
    }

    #[test]
    fn test_search_knn_k_larger_than_candidates() {
        let query = vec![0.0f32, 1.0f32];
        let candidates = vec![
            vec![0.0f32, 0.5f32],  // sim = 1.0
            vec![0.0f32, -1.0f32], // sim = -1.0
        ];

        let res = search_knn(&query, &candidates, 10);
        assert_eq!(res.len(), 2);
        assert_eq!(res[0].0, 0);
        assert_eq!(res[1].0, 1);
    }

    #[test]
    fn test_search_knn_simd_multi_chunk() {
        // 64-dimensional vectors (exercises multiple 8-lane SIMD chunks)
        let mut query = vec![0.0f32; 64];
        for (i, item) in query.iter_mut().enumerate() {
            *item = (i as f32) * 0.1;
        }

        let c0 = query.clone(); // identical: sim = 1.0
        let mut c1 = query.clone();
        c1.reverse(); // reversed
        let c2 = vec![0.0f32; 64]; // zeros: sim = 0.0

        let candidates = vec![c1, c2, c0];
        let res = search_knn(&query, &candidates, 3);
        assert_eq!(res.len(), 3);
        assert_eq!(res[0].0, 2); // c0 identical
        assert!((res[0].1 - 1.0).abs() < 1e-5);
        // c2 (zeros) should be last
        assert_eq!(res[2].0, 1);
        assert_eq!(res[2].1, 0.0);
    }
}
