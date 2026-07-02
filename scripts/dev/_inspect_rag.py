import sys
print("Starting...", flush=True)
from cache.smart_content import multi_query_rag, _extract_key_sentence
from cache.rag_engine import get_rag_engine

rag = get_rag_engine()
print(f"RAG indexed: {rag.is_indexed}", flush=True)

if not rag.is_indexed:
    print("RAG not indexed — needs files to index", flush=True)
    sys.exit(0)

results = multi_query_rag(
    rag,
    ["architecture", "dependencies"],
    top_k_per_query=16,
    min_relevance=0.04,
    dedup_threshold=0.75,
)

print(f"Got categories: {list(results.keys())}", flush=True)
for cat, blocks in results.items():
    print(f"=== {cat} ({len(blocks)} blocks) ===", flush=True)
    for b in blocks[:10]:
        key = _extract_key_sentence(b.text)
        key_short = (key[:55] + "...") if key and len(key) > 55 else (key or "(no prose)")
        print(f"  [{b.relevance:.2f}] {b.file_name:<28} {key_short}", flush=True)
    print(flush=True)
