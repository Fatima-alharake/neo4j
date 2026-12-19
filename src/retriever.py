"""Hybrid GraphRAG retriever: overlapping document chunking, vector/BM25 scoring, and graph expansion."""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

from src.config import AppConfig
from src.graph_store import GraphStore

_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "for",
        "from",
        "has",
        "have",
        "in",
        "is",
        "it",
        "must",
        "not",
        "of",
        "on",
        "or",
        "shall",
        "should",
        "that",
        "the",
        "this",
        "to",
        "we",
        "with",
    }
)


def _tokenize(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", text.lower()) if len(t) > 1 and t not in _STOPWORDS]


def chunk_document(
    text: str,
    source_title: str,
    chunk_size: int = 600,
    overlap: int = 100,
) -> list[dict[str, Any]]:
    """Split document text into overlapping passage chunks with deterministic IDs."""
    cleaned = text.strip()
    if not cleaned:
        return []

    chunks: list[dict[str, Any]] = []
    start = 0
    idx = 0
    n = len(cleaned)

    while start < n:
        end = min(n, start + chunk_size)
        if end < n:
            # Prefer breaking on a newline or sentence/space boundary near the end
            newline_pos = cleaned.rfind("\n", start + chunk_size // 2, end)
            space_pos = cleaned.rfind(" ", start + chunk_size // 2, end)
            if newline_pos != -1:
                end = newline_pos
            elif space_pos != -1:
                end = space_pos

        snippet = cleaned[start:end].strip()
        if snippet:
            chunks.append(
                {
                    "id": f"{source_title}::chunk-{idx}",
                    "source_title": source_title,
                    "index": idx,
                    "text": snippet,
                }
            )
            idx += 1

        if end >= n:
            break
        next_start = max(start + 1, end - overlap)
        start = next_start

    return chunks


def find_best_chunk_id(statement: str, chunks: list[dict[str, Any]]) -> str | None:
    """Find the chunk ID with highest token overlap for a requirement statement."""
    if not chunks:
        return None
    stmt_tokens = set(_tokenize(statement))
    if not stmt_tokens:
        return str(chunks[0]["id"])

    best_id = str(chunks[0]["id"])
    best_score = -1.0
    for c in chunks:
        c_tokens = set(_tokenize(str(c.get("text", ""))))
        if not c_tokens:
            continue
        score = len(stmt_tokens & c_tokens) / max(len(stmt_tokens), 1)
        if score > best_score:
            best_score = score
            best_id = str(c["id"])
    return best_id


def embed_texts(texts: list[str], config: AppConfig | None = None) -> list[list[float]] | None:
    """Compute embeddings via Gemini if configured; return None when offline/keyless."""
    if not texts:
        return None
    cfg = config or AppConfig()
    if not cfg.google_api_key:
        return None
    try:
        from langchain_google_genai import GoogleGenerativeAIEmbeddings

        embedder = GoogleGenerativeAIEmbeddings(
            model="models/text-embedding-004",
            google_api_key=cfg.google_api_key,
        )
        return embedder.embed_documents(texts)
    except Exception:
        return None


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return max(0.0, dot / (na * nb))


def _bm25_scores(query: str, docs: list[str], k1: float = 1.5, b: float = 0.75) -> list[float]:
    """Compute normalized pure-Python BM25 scores in [0.0, 1.0]."""
    q_tokens = _tokenize(query)
    if not q_tokens or not docs:
        return [0.0] * len(docs)

    tokenized_docs = [_tokenize(d) for d in docs]
    avg_len = sum(len(d) for d in tokenized_docs) / max(len(tokenized_docs), 1)
    n_docs = len(tokenized_docs)

    df: Counter[str] = Counter()
    for d_toks in tokenized_docs:
        for t in set(d_toks):
            df[t] += 1

    raw_scores: list[float] = []
    for d_toks in tokenized_docs:
        tf = Counter(d_toks)
        d_len = len(d_toks)
        score = 0.0
        for qt in q_tokens:
            if qt not in tf:
                continue
            freq = tf[qt]
            idf = math.log(1.0 + (n_docs - df[qt] + 0.5) / (df[qt] + 0.5))
            denom = freq + k1 * (1.0 - b + b * (d_len / max(avg_len, 1.0)))
            score += idf * (freq * (k1 + 1.0)) / max(denom, 1e-9)
        raw_scores.append(score)

    max_score = max(raw_scores) if raw_scores else 0.0
    if max_score <= 0.0:
        return [0.0] * len(docs)
    return [s / max_score for s in raw_scores]


def hybrid_retrieve(
    store: GraphStore,
    query: str,
    config: AppConfig | None = None,
    top_k: int = 5,
) -> dict[str, Any]:
    """Retrieve top source chunks (vector + BM25) and expand 1-2 hops across the graph."""
    snap = store.get_snapshot()
    chunks = [n for n in snap.nodes if n.get("label") == "Chunk"]
    reqs = [n for n in snap.nodes if n.get("label") == "Requirement"]
    node_map = {n["key"]: n for n in snap.nodes}

    # 1. Score chunks (BM25 + optional cosine similarity)
    scored_chunks: list[dict[str, Any]] = []
    if chunks:
        chunk_texts = [str(c.get("text", "")) for c in chunks]
        bm25 = _bm25_scores(query, chunk_texts)

        q_vec: list[float] | None = None
        if any(c.get("embedding") for c in chunks):
            vecs = embed_texts([query], config=config)
            if vecs:
                q_vec = vecs[0]

        for chunk, b_score in zip(chunks, bm25):
            emb = chunk.get("embedding")
            if q_vec is not None and isinstance(emb, list) and emb:
                v_score = _cosine_similarity(q_vec, emb)
                score = 0.65 * v_score + 0.35 * b_score
            else:
                score = b_score
            scored_chunks.append({**chunk, "score": round(score, 4)})

        scored_chunks.sort(key=lambda c: c["score"], reverse=True)
        top_chunks = [c for c in scored_chunks[:top_k] if c["score"] > 0]
        if not top_chunks:
            top_chunks = scored_chunks[: min(2, len(scored_chunks))]
    else:
        top_chunks = []

    top_chunk_keys = {c["key"] for c in top_chunks}

    # 2. Expand from top chunks to SUPPORTED_BY requirements + lexical requirement matches
    matched_req_keys: set[str] = set()
    for e in snap.edges:
        if e["type"] == "SUPPORTED_BY" and e["target"] in top_chunk_keys:
            matched_req_keys.add(e["source"])

    q_tokens = set(_tokenize(query))
    for r in reqs:
        r_tokens = set(_tokenize(f"{r.get('id', '')} {r.get('statement', '')} {r.get('metric', '')}"))
        if q_tokens and (q_tokens & r_tokens):
            matched_req_keys.add(r["key"])

    # 3. Expand 1-2 hops along CONFLICTS_WITH
    relevant_conflicts: list[dict[str, Any]] = []
    seen_conflict_pairs: set[tuple[str, str]] = set()
    for e in snap.edges:
        if e["type"] == "CONFLICTS_WITH":
            if not matched_req_keys or e["source"] in matched_req_keys or e["target"] in matched_req_keys:
                src_node = node_map.get(e["source"], {})
                dst_node = node_map.get(e["target"], {})
                from_id = str(src_node.get("id", e["source"]))
                to_id = str(dst_node.get("id", e["target"]))
                pair = (from_id, to_id)
                if pair not in seen_conflict_pairs:
                    seen_conflict_pairs.add(pair)
                    relevant_conflicts.append(
                        {
                            "from_id": from_id,
                            "to_id": to_id,
                            "reason": e.get("props", {}).get("reason", ""),
                        }
                    )
                matched_req_keys.add(e["source"])
                matched_req_keys.add(e["target"])

    # 4. Collect impacted subsystems for matched requirements
    impacted_subsystems: set[str] = set()
    matched_reqs: list[dict[str, Any]] = []
    for r_key in sorted(matched_req_keys):
        r_node = node_map.get(r_key)
        if not r_node:
            continue
        matched_reqs.append(r_node)
        ctx = store.get_requirement_context(str(r_node.get("id", "")))
        for sub in ctx["subsystems"]:
            if sub.get("name"):
                impacted_subsystems.add(str(sub["name"]))

    return {
        "chunks": top_chunks,
        "requirements": matched_reqs,
        "conflicts": relevant_conflicts,
        "subsystems": sorted(impacted_subsystems),
    }


def format_evidence(result: dict[str, Any]) -> str:
    """Format Hybrid GraphRAG retrieval output with source citations for LLM or fallback use."""
    chunks = result.get("chunks", [])
    reqs = result.get("requirements", [])
    conflicts = result.get("conflicts", [])
    subsystems = result.get("subsystems", [])

    lines: list[str] = []
    lines.append(f"Impacted Subsystems: {', '.join(subsystems) or 'None'}")

    lines.append("\n=== Cited Source Passages ===")
    if not chunks:
        lines.append("- No indexed source chunks found.")
    else:
        for c in chunks:
            cite = f"[{c.get('source_title', 'Source')} · chunk {c.get('index', 0)}]"
            excerpt = str(c.get("text", "")).replace("\n", " ").strip()
            if len(excerpt) > 280:
                excerpt = excerpt[:277] + "..."
            lines.append(f"- {cite} (score {c.get('score', 0.0)}): {excerpt}")

    lines.append("\n=== Linked Requirements ===")
    if not reqs:
        lines.append("- No matching requirements.")
    else:
        for r in reqs:
            lines.append(
                f"- {r.get('id')}: {r.get('statement')} "
                f"[Metric: {r.get('metric') or 'N/A'} | Status: {r.get('status')}]"
            )

    lines.append("\n=== Active Conflicts ([:CONFLICTS_WITH]) ===")
    if not conflicts:
        lines.append("- None.")
    else:
        for c in conflicts:
            lines.append(f"- 🔴 {c['from_id']} <-> {c['to_id']}: {c['reason']}")

    return "\n".join(lines)
