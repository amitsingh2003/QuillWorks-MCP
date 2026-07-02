# ADR 003 — Hybrid RAG with BM25 + FAISS + TF-IDF + RRF fusion

**Status:** Accepted  
**Date:** 2026-06-08  
**Deciders:** MAQ Software engineering team

---

## Context

Document generation quality depends on accurate retrieval of relevant workspace content. For a single section of a technical document, the RAG engine must surface the right source files, functions, and architectural decisions from potentially thousands of files.

Single-retriever approaches have known weaknesses:

| Approach | Strength | Weakness |
|----------|----------|---------|
| BM25 only | Exact keyword match; fast | Misses semantic paraphrases; vocabulary mismatch |
| Dense vector (FAISS) only | Semantic similarity; handles paraphrases | Misses exact-match requirements (API names, error codes) |
| TF-IDF only | Simple; no indexing cost | Does not scale; misses context |

Enterprise codebases contain a mix: precise API names (keyword-dense) and architectural concepts (semantically rich). No single retriever handles both well.

---

## Decision

Use a **hybrid retrieval pipeline** combining:
1. **BM25** (via Tantivy full-text index, or pure-Python fallback)
2. **FAISS dense vectors** (via `fastembed` embeddings — `BAAI/bge-small-en-v1.5`)
3. **TF-IDF sparse vectors** (scikit-learn, always available)

All three result lists are fused using **Reciprocal Rank Fusion** (RRF, k=60 — the standard academic value).

Hybrid retrieval is used for:
- Section-by-section content assembly during document generation
- The `query_workspace` tool
- RAPTOR hierarchical summary building (uses the hybrid retriever for cluster seeds)

---

## Consequences

**Positive:**
- Recall@5 is measurably higher than any single retriever on diverse codebases in our benchmarks.
- RRF is parameter-efficient — only `k` matters, and k=60 works well across all tested codebases without per-project tuning.
- Graceful degradation: if FAISS is not installed (`faiss-cpu` optional), the engine falls back to BM25+TF-IDF only. If Tantivy is not installed, pure-Python BM25 takes over.

**Negative:**
- Indexing time is higher than a single-retriever approach. Mitigated by:
  - Startup cache (LMDB) persists the full index state across restarts
  - Incremental manifest (`ScanDelta`) only re-indexes changed files
  - FAISS indexing runs with a 30-second timeout, and RAPTOR with 120 seconds
- Memory usage is higher (FAISS + BM25 + TF-IDF in memory). Mitigated by `max_memory_mb` config — FAISS is skipped when the cap is exceeded.
- `fastembed` model download (~45 MB) is required on first use. Subsequent uses are fully offline.
