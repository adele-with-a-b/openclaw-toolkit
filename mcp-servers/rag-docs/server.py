#!/usr/bin/env python3
"""RAG docs MCP server with hybrid ColBERT + BM25 search."""

import os, sys, hashlib, sqlite3
from pathlib import Path
from mcp.server.fastmcp import FastMCP

# Add parent dir so colbert_retriever is importable
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)).rsplit("/mcp-servers", 1)[0] + "/mcp-servers")
# Also check alongside the script itself (for deployed flat layout)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

DOCS_DIR = Path(os.environ.get("RAG_DOCS_DIR", os.path.expanduser("~/.openclaw/workspace-openclaw-expert/docs")))
DB_PATH = Path(os.environ.get("RAG_DB_PATH", os.path.expanduser("~/.openclaw/rag-docs.db")))
CHUNK_SIZE, CHUNK_OVERLAP = 800, 200
RRF_K = 60

mcp = FastMCP("rag-docs")
_retriever = None
_db = None
_chunk_map = []  # parallel to retriever docs: (file, content)


def chunk_text(text):
    chunks, start = [], 0
    while start < len(text):
        chunk = text[start:start + CHUNK_SIZE]
        if chunk.strip():
            chunks.append(chunk)
        start += CHUNK_SIZE - CHUNK_OVERLAP
    return chunks


def _init():
    global _retriever, _db, _chunk_map
    if _retriever is not None:
        return

    from colbert_retriever import ColBERTRetriever
    cache_path = os.environ.get("COLBERT_CACHE_PATH", os.path.expanduser("~/.openclaw/rag-docs-colbert.npz"))
    _retriever = ColBERTRetriever(cache_path=cache_path)

    # BM25 via FTS5
    _db = sqlite3.connect(str(DB_PATH))
    _db.execute("CREATE TABLE IF NOT EXISTS chunks(id INTEGER PRIMARY KEY, file TEXT, chunk_idx INTEGER, content TEXT)")
    _db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(content, chunk_id UNINDEXED)")
    _db.commit()

    count = _db.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
    if count == 0:
        all_texts, all_meta = [], []
        for f in sorted(DOCS_DIR.glob("*.md")):
            content = f.read_text(errors="ignore")
            for i, chunk in enumerate(chunk_text(content)):
                row = _db.execute("INSERT INTO chunks(file, chunk_idx, content) VALUES(?,?,?)", (f.name, i, chunk))
                _db.execute("INSERT INTO chunks_fts(content, chunk_id) VALUES(?,?)", (chunk, str(row.lastrowid)))
                all_texts.append(chunk)
                all_meta.append({"id": row.lastrowid, "file": f.name, "content": chunk})
        _db.commit()
        _retriever.encode_documents(all_texts, all_meta)
    else:
        rows = _db.execute("SELECT id, file, content FROM chunks ORDER BY id").fetchall()
        texts = [r[2] for r in rows]
        meta = [{"id": r[0], "file": r[1], "content": r[2]} for r in rows]
        _retriever.encode_documents(texts, meta)

    _chunk_map = [(m["file"], m["content"]) for m in (all_meta if count == 0 else meta)]


def rrf_merge(colbert_results, bm25_results, k=RRF_K):
    scores = {}
    items = {}
    for rank, (score, meta) in enumerate(colbert_results):
        cid = meta["id"]
        scores[cid] = scores.get(cid, 0) + 1.0 / (k + rank + 1)
        items[cid] = meta
    for rank, (cid, file, content) in enumerate(bm25_results):
        scores[cid] = scores.get(cid, 0) + 1.0 / (k + rank + 1)
        if cid not in items:
            items[cid] = {"id": cid, "file": file, "content": content}
    ranked = sorted(scores.items(), key=lambda x: -x[1])
    return [(items[cid], score) for cid, score in ranked if cid in items]


@mcp.tool()
def search_docs(query: str, top_k: int = 8) -> str:
    """Search documentation using hybrid ColBERT + BM25 search. ColBERT provides token-level semantic matching while BM25 catches exact keyword matches. Returns the most relevant chunks."""
    _init()
    fetch_n = top_k * 3

    # ColBERT search
    colbert_results = _retriever.search(query, top_k=fetch_n)

    # BM25 search
    bm25_rows = _db.execute("""
        SELECT CAST(f.chunk_id AS INTEGER), c.file, c.content
        FROM chunks_fts f JOIN chunks c ON c.id = CAST(f.chunk_id AS INTEGER)
        WHERE chunks_fts MATCH ?
        ORDER BY rank LIMIT ?
    """, (query, fetch_n)).fetchall()

    merged = rrf_merge(colbert_results, bm25_rows)
    if not merged:
        return "No relevant documentation found."

    return "\n\n---\n\n".join(
        f"**{item['file']}** (score: {score:.4f})\n{item['content']}"
        for item, score in merged[:top_k]
    )


if __name__ == "__main__":
    mcp.run()
