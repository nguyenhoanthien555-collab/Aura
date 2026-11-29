"""
Unit tests for high-performance native Top-K KNN Search in memory/semantic.py and semantic-rs.
"""

import pytest
import math
from memory.semantic import search_knn, cosine, _rust_semantic


def test_search_knn_basic_ranking():
    query = [1.0, 0.0]
    candidates = [
        [0.0, 1.0],         # idx 0: orthogonal, sim = 0.0
        [1.0, 0.0],         # idx 1: exact match, sim = 1.0
        [0.7071068, 0.7071068], # idx 2: 45 degrees, sim ~ 0.7071
        [-1.0, 0.0],        # idx 3: opposite, sim = -1.0
    ]

    # Ask for Top-2
    top2 = search_knn(query, candidates, 2)
    assert len(top2) == 2
    assert top2[0][0] == 1  # candidate 1 is highest
    assert abs(top2[0][1] - 1.0) < 1e-5
    assert top2[1][0] == 2  # candidate 2 is second highest
    assert abs(top2[1][1] - 0.7071068) < 1e-4


def test_search_knn_k_truncation():
    query = [0.0, 1.0]
    candidates = [
        [0.0, 0.5],   # sim = 1.0
        [0.0, -1.0],  # sim = -1.0
        [0.0, 0.8],   # sim = 1.0
        [1.0, 0.0],   # sim = 0.0
    ]

    top1 = search_knn(query, candidates, 1)
    assert len(top1) == 1
    assert top1[0][1] == 1.0

    top3 = search_knn(query, candidates, 3)
    assert len(top3) == 3
    # Check descending order
    assert top3[0][1] >= top3[1][1] >= top3[2][1]


def test_search_knn_simd_high_dimension():
    # 384-dimensional vectors matching all-MiniLM-L6-v2 embeddings
    dim = 384
    query = [float(i) / float(dim) for i in range(dim)]
    c0 = list(query)
    c1 = list(reversed(query))
    c2 = [0.0] * dim

    candidates = [c1, c2, c0]
    top = search_knn(query, candidates, 3)
    assert len(top) == 3
    assert top[0][0] == 2  # c0 is identical
    assert abs(top[0][1] - 1.0) < 1e-5
    assert top[2][0] == 1  # c2 (zeros) is last
    assert top[2][1] == 0.0


def test_search_knn_empty_edge_cases():
    assert search_knn([], [[1.0, 2.0]], 5) == []
    assert search_knn([1.0, 2.0], [], 5) == []
    assert search_knn([1.0, 2.0], [[1.0, 2.0]], 0) == []
    assert search_knn([1.0, 2.0], [[1.0, 2.0]], -1) == []


def test_search_knn_fallback_parity(monkeypatch):
    """Verify that pure-Python fallback produces equivalent results to Rust native."""
    query = [1.0, 2.0, 3.0, 4.0]
    candidates = [
        [4.0, 3.0, 2.0, 1.0],
        [1.0, 2.0, 3.0, 4.0],
        [0.0, 0.0, 0.0, 0.0],
        [-1.0, -2.0, -3.0, -4.0],
    ]

    # Native result
    native_result = search_knn(query, candidates, 3)

    # Force fallback by monkeypatching _rust_semantic to None
    import memory.semantic as sem
    monkeypatch.setattr(sem, "_rust_semantic", None)
    fallback_result = sem.search_knn(query, candidates, 3)

    assert len(native_result) == len(fallback_result) == 3
    for (n_idx, n_sim), (f_idx, f_sim) in zip(native_result, fallback_result):
        assert n_idx == f_idx
        assert abs(n_sim - f_sim) < 1e-5
