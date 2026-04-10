#!/usr/bin/env python3
"""OpenClaw docs RAG MCP server using official MCP SDK."""

import os, hashlib, sqlite3, struct, requests
from pathlib import Path
from mcp.server.fastmcp import FastMCP

DOCS_DIR = Path(os.environ.get("RAG_DOCS_DIR", os.path.expanduser("~/.openclaw/workspace-openclaw-expert/docs")))
DB_PATH = Path(os.environ.get("RAG_DB_PATH", os.path.expanduser("~/.openclaw/rag-docs.db")))
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
EMBED_MODEL = os.environ.get("RAG_EMBED_MODEL", "nomic-embed-text")
CHUNK_SIZE, CHUNK_OVERLAP, TOP_K = 800, 200, 8

mcp = FastMCP("openclaw-docs-rag")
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
        _db.execute("CREATE TABLE IF NOT EXISTS chunks(id INTEGER PRIMARY KEY, file TEXT, chunk_idx INTEGER, content TEXT, hash TEXT)")
        _db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS chunks_vec USING vec0(id INTEGER PRIMARY KEY, embedding float[768])")
        _db.commit()
        count = _db.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        if count == 0:
            for f in sorted(DOCS_DIR.glob("*.md")):
                content = f.read_text(errors="ignore")
                h = hashlib.md5(content.encode()).hexdigest()
                for i, chunk in enumerate(chunk_text(content)):
                    vec = embed(chunk)
                    row = _db.execute("INSERT INTO chunks(file, chunk_idx, content, hash) VALUES(?,?,?,?)", (f.name, i, chunk, h))
                    _db.execute("INSERT INTO chunks_vec(id, embedding) VALUES(?,?)", (row.lastrowid, serialize_f32(vec)))
            _db.commit()
    return _db

@mcp.tool()
def search_docs(query: str, top_k: int = 8) -> str:
    """Search the OpenClaw documentation. Returns the most relevant chunks for a query. Use this to find information about OpenClaw configuration, CLI commands, tools, skills, plugins, gateway settings, channels, troubleshooting, and any other OpenClaw topic."""
    db = get_db()
    qvec = embed(query)
    rows = db.execute("""
        SELECT c.file, c.content, v.distance
        FROM chunks_vec v JOIN chunks c ON c.id = v.id
        WHERE v.embedding MATCH ? AND k = ?
        ORDER BY v.distance
    """, (serialize_f32(qvec), top_k)).fetchall()
    if not rows:
        return "No relevant documentation found."
    return "\n\n---\n\n".join(f"**{r[0]}** (relevance: {round(1-r[2],4)})\n{r[1]}" for r in rows)

if __name__ == "__main__":
    mcp.run()
