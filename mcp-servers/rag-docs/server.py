#!/usr/bin/env python3
"""RAG docs MCP server with hybrid BM25+vector search and Reciprocal Rank Fusion."""

import os, hashlib, sqlite3, struct, requests
from pathlib import Path
from mcp.server.fastmcp import FastMCP

DOCS_DIR = Path(os.environ.get("RAG_DOCS_DIR", os.path.expanduser("~/.openclaw/workspace-openclaw-expert/docs")))
DB_PATH = Path(os.environ.get("RAG_DB_PATH", os.path.expanduser("~/.openclaw/rag-docs.db")))
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
EMBED_MODEL = os.environ.get("RAG_EMBED_MODEL", "nomic-embed-text")
CHUNK_SIZE, CHUNK_OVERLAP = 800, 200
RRF_K = 60  # Reciprocal Rank Fusion constant

mcp = FastMCP("rag-docs")
_db = None


def embed(text):
    r = requests.post(f"{OLLAMA_URL}/api/embed", json={"model": EMBED_MODEL, "input": text})
    r.raise_for_status()
    return r.json()["embeddings"][0]


def serialize_f32(vec):
    return struct.pack(f"{len(vec)}f", *vec)


def chunk_text(text):
    chunks, start = [], 0
    while start < len(text):
        chunk = text[start:start + CHUNK_SIZE]
        if chunk.strip():
            chunks.append(chunk)
        start += CHUNK_SIZE - CHUNK_OVERLAP
    return chunks


def get_db():
    global _db
    if _db is None:
        import sqlite_vec
        _db = sqlite3.connect(str(DB_PATH))
        _db.enable_load_extension(True)
        sqlite_vec.load(_db)
        # Vector table
        _db.execute("CREATE TABLE IF NOT EXISTS chunks(id INTEGER PRIMARY KEY, file TEXT, chunk_idx INTEGER, content TEXT, hash TEXT)")
        _db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS chunks_vec USING vec0(id INTEGER PRIMARY KEY, embedding float[768])")
        # FTS5 table for BM25
        _db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(content, chunk_id UNINDEXED)")
        _db.commit()
        count = _db.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        if count == 0:
            for f in sorted(DOCS_DIR.glob("*.md")):
                content = f.read_text(errors="ignore")
                h = hashlib.md5(content.encode()).hexdigest()
                for i, chunk in enumerate(chunk_text(content)):
                    vec = embed(chunk)
                    row = _db.execute("INSERT INTO chunks(file, chunk_idx, content, hash) VALUES(?,?,?,?)", (f.name, i, chunk, h))
                    rid = row.lastrowid
                    _db.execute("INSERT INTO chunks_vec(id, embedding) VALUES(?,?)", (rid, serialize_f32(vec)))
                    _db.execute("INSERT INTO chunks_fts(content, chunk_id) VALUES(?,?)", (chunk, str(rid)))
            _db.commit()
    return _db


def rrf_merge(vec_results, bm25_results, k=RRF_K):
    """Reciprocal Rank Fusion: merge two ranked lists into one."""
    scores = {}
    for rank, (chunk_id, file, content) in enumerate(vec_results):
        scores[chunk_id] = scores.get(chunk_id, 0) + 1.0 / (k + rank + 1)
    for rank, (chunk_id, file, content) in enumerate(bm25_results):
        scores[chunk_id] = scores.get(chunk_id, 0) + 1.0 / (k + rank + 1)
    # Build lookup
    all_items = {r[0]: r for r in vec_results}
    all_items.update({r[0]: r for r in bm25_results})
    ranked = sorted(scores.items(), key=lambda x: -x[1])
    return [(all_items[cid], score) for cid, score in ranked if cid in all_items]


@mcp.tool()
def search_docs(query: str, top_k: int = 8) -> str:
    """Search documentation using hybrid BM25+vector search. Returns the most relevant chunks for a query. Use this to find information about configuration, CLI commands, tools, skills, plugins, gateway settings, channels, troubleshooting, and any other topic in the indexed docs."""
    db = get_db()
    fetch_n = top_k * 3  # over-fetch for fusion

    # Vector search
    qvec = embed(query)
    vec_rows = db.execute("""
        SELECT c.id, c.file, c.content
        FROM chunks_vec v JOIN chunks c ON c.id = v.id
        WHERE v.embedding MATCH ? AND k = ?
        ORDER BY v.distance
    """, (serialize_f32(qvec), fetch_n)).fetchall()

    # BM25 search
    bm25_rows = db.execute("""
        SELECT CAST(f.chunk_id AS INTEGER), c.file, c.content
        FROM chunks_fts f JOIN chunks c ON c.id = CAST(f.chunk_id AS INTEGER)
        WHERE chunks_fts MATCH ?
        ORDER BY rank
        LIMIT ?
    """, (query, fetch_n)).fetchall()

    # Merge with RRF
    merged = rrf_merge(vec_rows, bm25_rows)
    if not merged:
        return "No relevant documentation found."

    return "\n\n---\n\n".join(
        f"**{item[1]}** (score: {score:.4f})\n{item[2]}"
        for item, score in merged[:top_k]
    )


if __name__ == "__main__":
    mcp.run()
