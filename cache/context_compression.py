"""
cache/context_compression.py – Compress RAG results to fit token budgets.

Before feeding RAG results into spec builders, this module compresses
retrieved chunks to essential information within a character budget.

v2 improvements:
  - Priority-based budget allocation (high-relevance chunks get more space)
  - Smarter truncation at natural boundaries (paragraphs/sentences)
  - Content deduplication across chunks
  - File-grouped compression for coherent narratives
"""

from __future__ import annotations

import logging
import re
from typing import Dict, List, Set

logger = logging.getLogger(__name__)


# Default budget (~5000 tokens × 4 chars/token) — increased from 12000
DEFAULT_CHAR_BUDGET = 20000


def compress_context(
    chunks: List[dict],
    char_budget: int = DEFAULT_CHAR_BUDGET,
    min_relevance: float = 0.02,
) -> str:
    """
    Compress retrieved RAG chunks to fit within a character budget.

    v2 strategies:
      - Filter chunks below min_relevance score
      - Allocate more space to high-relevance chunks
      - Remove excessive blank lines
      - Truncate at sentence/paragraph boundaries
      - Deduplicate similar content

    Args:
        chunks: List of chunk dicts with "text" and "score" fields.
        char_budget: Maximum total characters in output.
        min_relevance: Minimum relevance score to include.

    Returns:
        Compressed context string with separator between chunks.
    """
    if not chunks:
        return ""

    # Filter by relevance
    filtered = [c for c in chunks if c.get("score", 1.0) >= min_relevance]
    if not filtered:
        filtered = chunks[:5]  # fallback: take top 5 regardless

    # Deduplicate similar chunks
    filtered = _deduplicate_chunks(filtered)

    # Priority-based allocation: higher-scored chunks get more budget
    total_score = sum(c.get("score", 0.5) for c in filtered) or 1.0
    allocations = []
    for chunk in filtered:
        weight = chunk.get("score", 0.5) / total_score
        # Each chunk gets proportional budget, min 100 chars
        allocation = max(100, int(char_budget * weight * 1.5))  # 1.5x since not all will use full allocation
        allocations.append(allocation)

    result_parts: List[str] = []
    chars_used = 0

    for chunk, alloc in zip(filtered, allocations):
        text = chunk.get("text", "")
        if not text:
            continue

        remaining = char_budget - chars_used
        if remaining <= 50:
            break

        # Compress whitespace
        compressed = _compress_text(text)

        # Apply per-chunk allocation (capped by remaining budget)
        max_for_this = min(alloc, remaining)
        if len(compressed) > max_for_this:
            compressed = _smart_truncate(compressed, max_for_this)

        if not compressed:
            continue

        result_parts.append(compressed)
        chars_used += len(compressed) + 5  # +5 for separator

    return "\n---\n".join(result_parts)


def compress_for_spec(
    chunks: List[dict],
    max_sections: int = 12,
    chars_per_section: int = 2000,
    min_relevance: float = 0.02,
) -> List[dict]:
    """
    Compress and organize chunks for document spec building.

    Groups chunks by file and returns structured summaries
    suitable for section generation.

    v2 improvements:
      - Higher char budget per section (2000 vs 1500)
      - More sections allowed (12 vs 10)
      - Relevance filtering before grouping
      - Better text summarization

    Args:
        chunks: RAG query results.
        max_sections: Maximum number of grouped sections.
        chars_per_section: Max chars per grouped section.
        min_relevance: Minimum score to include.

    Returns:
        List of dicts: {"file": str, "summary": str, "relevance": float}
    """
    if not chunks:
        return []

    # Filter by relevance
    filtered = [c for c in chunks if c.get("score", 1.0) >= min_relevance]
    if not filtered:
        filtered = chunks[:max_sections]

    # Group by file
    by_file: Dict[str, List[dict]] = {}
    for chunk in filtered:
        file_path = chunk.get("file_path", "unknown")
        by_file.setdefault(file_path, []).append(chunk)

    # Build compressed summaries per file
    sections: List[dict] = []
    for file_path, file_chunks in list(by_file.items())[:max_sections]:
        combined_text = "\n".join(
            _compress_text(c.get("text", "")) for c in file_chunks
        )
        # Smart truncation instead of brute cut
        if len(combined_text) > chars_per_section:
            combined_text = _smart_truncate(combined_text, chars_per_section)

        avg_score = sum(c.get("score", 0.5) for c in file_chunks) / len(file_chunks)

        sections.append({
            "file": file_path,
            "summary": combined_text,
            "relevance": round(avg_score, 3),
        })

    # Sort by relevance (highest first)
    sections.sort(key=lambda s: s["relevance"], reverse=True)
    return sections


def _deduplicate_chunks(chunks: List[dict], threshold: float = 0.7) -> List[dict]:
    """Remove chunks that are too similar to already-seen content."""
    seen_fingerprints: Set[str] = set()
    unique: List[dict] = []

    for chunk in chunks:
        text = chunk.get("text", "")
        if not text:
            continue

        # Create a fingerprint from normalized key words
        fp = _fingerprint(text)

        # Check overlap with existing fingerprints
        is_dup = False
        for seen_fp in seen_fingerprints:
            overlap = _word_overlap(fp, seen_fp)
            if overlap > threshold:
                is_dup = True
                break

        if not is_dup:
            seen_fingerprints.add(fp)
            unique.append(chunk)

    return unique


def _fingerprint(text: str) -> str:
    """Create a word-based fingerprint for dedup comparison."""
    # Normalize: lowercase, extract words
    words = re.findall(r"[a-zA-Z_][a-zA-Z0-9_]+", text.lower())
    # Use first 30 significant words as fingerprint
    significant = [w for w in words if len(w) > 3][:30]
    return " ".join(significant)


def _word_overlap(fp1: str, fp2: str) -> float:
    """Calculate word overlap ratio between two fingerprints."""
    words1 = set(fp1.split())
    words2 = set(fp2.split())
    if not words1 or not words2:
        return 0.0
    intersection = words1 & words2
    return len(intersection) / min(len(words1), len(words2))


def _close_unclosed_code_fence(text: str) -> str:
    """If `text` contains an odd number of ``` fences, append a closing fence
    so downstream markdown parsers don't treat trailing content as code."""
    if text.count("```") % 2 == 1:
        sep = "" if text.endswith("\n") else "\n"
        return text + sep + "```"
    return text


def _smart_truncate(text: str, max_chars: int) -> str:
    """Truncate text at a natural boundary instead of mid-word.

    Always closes any unclosed ``` code fence in the result.
    """
    if len(text) <= max_chars:
        return text

    truncated = text[:max_chars]

    # Try paragraph boundary
    para_break = truncated.rfind("\n\n")
    if para_break > max_chars * 0.6:
        return _close_unclosed_code_fence(truncated[:para_break].rstrip())

    # Try line boundary
    line_break = truncated.rfind("\n")
    if line_break > max_chars * 0.7:
        return _close_unclosed_code_fence(truncated[:line_break].rstrip())

    # Try sentence boundary
    for sep in (". ", ".\n", "! ", "? "):
        sent_break = truncated.rfind(sep)
        if sent_break > max_chars * 0.7:
            return _close_unclosed_code_fence(truncated[:sent_break + 1].rstrip())

    # Word boundary
    word_break = truncated.rfind(" ")
    if word_break > max_chars * 0.8:
        return _close_unclosed_code_fence(truncated[:word_break] + "...")

    return _close_unclosed_code_fence(truncated[:max_chars - 3] + "...")


def _compress_text(text: str) -> str:
    """
    Compress a single text chunk by removing redundant whitespace.

    Preserves code structure but removes excessive blank lines.
    """
    # Remove trailing whitespace from each line
    lines = [line.rstrip() for line in text.split("\n")]

    # Collapse 3+ consecutive blank lines to 1
    result_lines: List[str] = []
    blank_count = 0
    for line in lines:
        if not line:
            blank_count += 1
            if blank_count <= 1:
                result_lines.append(line)
        else:
            blank_count = 0
            result_lines.append(line)

    return "\n".join(result_lines).strip()


# ── RECOMP – extractive context compression ───────────────────────────────────

def recomp_extract(
    chunks: List[dict],
    query: str,
    char_budget: int = DEFAULT_CHAR_BUDGET,
    min_sentence_chars: int = 30,
) -> str:
    """
    RECOMP extractive compression: keep ONLY sentences from retrieved chunks
    that are relevant to *query*, staying within *char_budget*.

    Unlike ``compress_context()`` which truncates whole chunks, RECOMP works
    at sentence granularity — irrelevant sentences are discarded entirely,
    producing a denser, more focused context string.

    Algorithm (extractive variant of RECOMP):
      1. Tokenize each chunk into sentences.
      2. Score each sentence by Jaccard overlap with the query tokens.
         If an embedding backend is available, uses cosine similarity instead.
      3. Sort all sentences by score, take highest-scoring until budget exhausted.
      4. Return sentences in their original document order.

    Reference: Xu et al. 2023 "RECOMP: Improving Retrieval-Augmented LMs with
               Compressors"  https://arxiv.org/abs/2310.04408
    """
    if not chunks:
        return ""

    import re as _re

    # Tokenize query
    q_tokens = set(_re.findall(r"[a-zA-Z]{3,}", query.lower()))

    # Optional: embed query for cosine scoring
    q_vec = None
    try:
        from cache.embedding_engine import get_embedding_engine
        q_vec = get_embedding_engine().embed(query[:256])
    except Exception:
        pass   # fallback to Jaccard

    def _score_sentence(sent: str) -> float:
        if not sent.strip():
            return 0.0
        if q_vec is not None:
            try:
                from cache.embedding_engine import get_embedding_engine
                s_vec = get_embedding_engine().embed(sent[:256])
                # Cosine similarity (vectors are L2-normalised)
                dot = sum(a * b for a, b in zip(q_vec, s_vec))
                return max(0.0, dot)
            except Exception:
                pass
        # Jaccard fallback
        s_tokens = set(_re.findall(r"[a-zA-Z]{3,}", sent.lower()))
        if not s_tokens:
            return 0.0
        union = q_tokens | s_tokens
        return len(q_tokens & s_tokens) / len(union) if union else 0.0

    # Collect and score all sentences across all chunks
    ScoredSent = tuple   # (score: float, chunk_rank: int, sent_idx: int, text: str)
    all_sentences: List[ScoredSent] = []
    for chunk_rank, chunk in enumerate(chunks):
        text = chunk.get("text", "")
        sentences = _re.split(r"(?<=[.!?\n])\s+", text)
        for si, sent in enumerate(sentences):
            sent = sent.strip()
            if len(sent) < min_sentence_chars:
                continue
            score = _score_sentence(sent)
            all_sentences.append((score, chunk_rank, si, sent))

    if not all_sentences:
        return compress_context(chunks, char_budget)  # fallback to basic compression

    # Sort by score descending, then greedily fill budget
    all_sentences.sort(key=lambda x: x[0], reverse=True)

    selected: List[ScoredSent] = []
    chars_used = 0
    for item in all_sentences:
        sent_len = len(item[3]) + 2  # +2 for separator
        if chars_used + sent_len > char_budget:
            continue
        selected.append(item)
        chars_used += sent_len

    if not selected:
        return compress_context(chunks, char_budget)

    # Restore original document order
    selected.sort(key=lambda x: (x[1], x[2]))

    result = " ".join(item[3] for item in selected)
    logger.debug(
        "RECOMP: %d chunks → %d sentences → %d chars (budget=%d)",
        len(chunks), len(selected), len(result), char_budget,
    )
    return result


# ── TOKEN-LEVEL SEMANTIC PRUNING (LLMLingua-inspired) ─────────────────────────

# Token importance categories — determines which tokens can be safely dropped.
# Inspired by LLMLingua's perplexity-based pruning but uses heuristic token
# classification instead of a distillation model (zero external dependencies).

_FILLER_PATTERNS: List[str] = [
    # Conversational filler that adds no factual content
    r"\b(basically|essentially|actually|obviously|clearly|simply|just|really|very)\b",
    # Redundant transition phrases
    r"\b(in order to|as a matter of fact|it is worth noting that|"
    r"it should be noted that|it is important to note|needless to say|"
    r"as mentioned earlier|as previously stated|at the end of the day)\b",
    # Hedging language (safe to remove in factual documentation)
    r"\b(perhaps|maybe|possibly|arguably|somewhat|relatively|rather|fairly)\b",
    # Verbose connectors replaceable by punctuation
    r"\b(in addition to this|furthermore|moreover|additionally|consequently|"
    r"nevertheless|notwithstanding|accordingly)\b",
]

_FILLER_RE = re.compile("|".join(_FILLER_PATTERNS), re.IGNORECASE)

# High-value token patterns that must NEVER be pruned
_PRESERVE_PATTERNS = re.compile(
    r"(?:"
    r"[A-Z][a-zA-Z]+(?:\.[A-Z][a-zA-Z]+)+"  # Qualified names: Module.Class.method
    r"|[a-z_][a-z0-9_]*\("                    # Function calls: func_name(
    r"|`[^`]+`"                                # Inline code
    r"|https?://\S+"                           # URLs
    r"|\b\d+\.\d+\.\d+"                       # Version numbers
    r"|\b[A-Z]{2,}\b"                          # Acronyms (API, REST, SQL)
    r"|->|=>|::|<-"                            # Operator tokens
    r")"
)


def token_prune(
    text: str,
    target_ratio: float = 0.6,
    preserve_code_blocks: bool = True,
) -> str:
    """
    LLMLingua-inspired token-level pruning for factual text.

    Unlike sentence-level RECOMP, this operates at the word/phrase level:
      1. Identify and remove filler words/phrases (hedging, transitions)
      2. Collapse verbose constructions into concise equivalents
      3. Preserve all technical tokens (code refs, versions, acronyms)
      4. Remove redundant articles before technical terms

    Target ratio controls how aggressively to prune (0.6 = keep ~60% of tokens).
    Actual ratio depends on how much filler exists — technical text has less to prune.

    Args:
        text: Input text to prune.
        target_ratio: Target output/input ratio (0.0–1.0). Lower = more aggressive.
        preserve_code_blocks: If True, never modify fenced code blocks.

    Returns:
        Pruned text with filler removed but all factual content intact.
    """
    if not text or target_ratio >= 1.0:
        return text

    original_len = len(text)

    # Split code blocks out (never prune inside them)
    if preserve_code_blocks:
        parts = re.split(r"(```[\s\S]*?```)", text)
    else:
        parts = [text]

    pruned_parts: List[str] = []
    for i, part in enumerate(parts):
        if preserve_code_blocks and i % 2 == 1:
            # This is a code block — keep verbatim
            pruned_parts.append(part)
        else:
            pruned_parts.append(_prune_prose(part, target_ratio))

    result = "".join(pruned_parts)

    # Final whitespace cleanup
    result = re.sub(r"  +", " ", result)
    result = re.sub(r"\n{3,}", "\n\n", result)
    # Clean orphan punctuation left by removed phrases
    result = re.sub(r"^\s*[,;]\s*", "", result)  # leading comma/semicolon
    result = re.sub(r"\s*,\s*,", ",", result)    # double commas
    result = re.sub(r",\s*\.", ".", result)       # comma before period

    pruned_len = len(result)
    actual_ratio = pruned_len / original_len if original_len else 1.0
    logger.debug(
        "token_prune: %d → %d chars (%.0f%% retained, target=%.0f%%)",
        original_len, pruned_len, actual_ratio * 100, target_ratio * 100,
    )
    return result


def _prune_prose(text: str, target_ratio: float) -> str:
    """Apply pruning rules to prose text (not code)."""
    # Phase 1: Remove filler patterns
    pruned = _FILLER_RE.sub("", text)

    # Phase 2: Collapse verbose constructions
    pruned = _collapse_verbose(pruned)

    # Phase 2b: Clean up punctuation artifacts from removals
    pruned = re.sub(r"\.\s*,\s*", ". ", pruned)   # ". , " → ". "
    pruned = re.sub(r",\s*,", ",", pruned)         # ",," → ","
    pruned = re.sub(r"(?<=\.)\s*,\s*", " ", pruned)  # sentence start comma
    pruned = re.sub(r"^\s*[,;]\s*", "", pruned, flags=re.MULTILINE)  # line-leading comma

    # Phase 3: Remove redundant articles before technical terms
    # "the API endpoint" → "API endpoint" (in technical docs)
    pruned = re.sub(r"\b(the|a|an)\s+([A-Z][a-zA-Z]+|`[^`]+`)", r"\2", pruned)

    # Phase 4: If still above target, do progressive word-level pruning
    if target_ratio < 0.5:
        pruned = _aggressive_prune(pruned)

    return pruned


# Verbose → concise replacements
_VERBOSE_MAP = [
    (r"\bin order to\b", "to"),
    (r"\bdue to the fact that\b", "because"),
    (r"\bfor the purpose of\b", "for"),
    (r"\bin the event that\b", "if"),
    (r"\bat this point in time\b", "now"),
    (r"\bprior to\b", "before"),
    (r"\bsubsequent to\b", "after"),
    (r"\bin the process of\b", "while"),
    (r"\bwith regard to\b", "about"),
    (r"\bin spite of\b", "despite"),
    (r"\bby means of\b", "using"),
    (r"\bon the basis of\b", "based on"),
    (r"\bhas the ability to\b", "can"),
    (r"\bis able to\b", "can"),
    (r"\bmake use of\b", "use"),
    (r"\btake into consideration\b", "consider"),
    (r"\ba large number of\b", "many"),
    (r"\ba small number of\b", "few"),
    (r"\bin close proximity to\b", "near"),
    (r"\bat the present time\b", "currently"),
]


def _collapse_verbose(text: str) -> str:
    """Replace verbose multi-word phrases with concise equivalents."""
    for pattern, replacement in _VERBOSE_MAP:
        text = re.sub(pattern, replacement, text, flags=re.IGNORECASE)
    return text


def _aggressive_prune(text: str) -> str:
    """
    More aggressive pruning for very tight budgets.

    Removes parenthetical asides and trailing explanations
    that add context but not core facts.
    """
    # Remove parenthetical asides: "The system (which was built in 2024) uses..."
    # → "The system uses..."
    text = re.sub(r"\s*\([^)]{10,80}\)", "", text)

    # Remove trailing "i.e." / "e.g." clauses
    text = re.sub(r",\s*(?:i\.e\.|e\.g\.)[^.]*", "", text)

    # Remove "Note: ..." sentences (meta-commentary)
    text = re.sub(r"(?:Note|NB|Caveat):\s*[^.]+\.\s*", "", text)

    return text
