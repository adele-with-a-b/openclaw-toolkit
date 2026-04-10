#!/usr/bin/env python3
"""Semantic cache MCP server — caches LLM responses and returns cached answers for semantically similar queries."""

import os, time, sqlite3, struct, hashlib, json, requests
from pathlib import Path
from mcp.server.fastmcp import FastMCP

DB_PATH = Path(os.environ.get("CACHE_DB_PATH", os.path.expanduser("~/.openclaw/semantic-cache.db")))
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
EMBED_MODEL = os.environ.get("EMBED_MODEL", "nomic-embed-text")
SIMILARITY_THRESHOLD = float(os.environ.get("CACHE_THRESHOLD", "0.50"))
TTL_HOURS = int(os.environ.get("CACHE_TTL_HOURS", "72"))
MAX_ENTRIES = int(os.environ.get("CACHE_MAX_ENTRIES", "1000"))

mcp = FastMCP("semantic-cache")
_db = None


def _embed(text):
    r = requests.post(f"{OLLAMA_URL}/api/embed", json={"model": EMBED_MODEL, "input": text}, timeout=30)
    r.raise_for_status()
    return r.json()["embeddings"][0]


def _serialize(vec):
    return struct.pack(f"{len(vec)}f", *vec)


def _get_db():
    global _db
    if _db is None:
        import sqlite_vec
        _db = sqlite3.connect(str(DB_PATH))
        _db.enable_load_extension(True)
        sqlite_vec.load(_db)
        _db.execute("""CREATE TABLE IF NOT EXISTS cache(
            id INTEGER PRIMARY KEY, query TEXT, response TEXT,
            agent TEXT, created_at REAL, hits INTEGER DEFAULT 0)""")
        _db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS cache_vec USING vec0(id INTEGER PRIMARY KEY, embedding float[768])")
        _db.commit()
    return _db


def _evict(db):
    """Remove expired entries and enforce max size."""
    cutoff = time.time() - (TTL_HOURS * 3600)
    expired = db.execute("SELECT id FROM cache WHERE created_at < ?", (cutoff,)).fetchall()
    for (eid,) in expired:
        db.execute("DELETE FROM cache WHERE id = ?", (eid,))
        db.execute("DELETE FROM cache_vec WHERE id = ?", (eid,))
    count = db.execute("SELECT COUNT(*) FROM cache").fetchone()[0]
    if count > MAX_ENTRIES:
        excess = db.execute("SELECT id FROM cache ORDER BY hits ASC, created_at ASC LIMIT ?", (count - MAX_ENTRIES,)).fetchall()
        for (eid,) in excess:
            db.execute("DELETE FROM cache WHERE id = ?", (eid,))
            db.execute("DELETE FROM cache_vec WHERE id = ?", (eid,))
    db.commit()


@mcp.tool()
def cache_lookup(query: str, agent: str = "") -> str:
    """Check if a semantically similar query has been answered before.
    Returns the cached response if found (similarity > threshold), or 'CACHE_MISS' if not.
    Use this before making expensive LLM API calls to save tokens and money.

    Args:
        query: The query to look up
        agent: Optional agent ID to scope the cache
    """
    db = _get_db()
    qvec = _embed(query)
    rows = db.execute("""
        SELECT c.id, c.query, c.response, c.agent, v.distance
        FROM cache_vec v JOIN cache c ON c.id = v.id
        WHERE v.embedding MATCH ? AND k = 3
        ORDER BY v.distance
    """, (_serialize(qvec),)).fetchall()

    for row_id, cached_query, response, cached_agent, distance in rows:
        similarity = 1 - distance
        if similarity >= SIMILARITY_THRESHOLD:
            if agent and cached_agent and agent != cached_agent:
                continue
            db.execute("UPDATE cache SET hits = hits + 1 WHERE id = ?", (row_id,))
            db.commit()
            return json.dumps({"status": "HIT", "similarity": round(similarity, 4), "cached_query": cached_query, "response": response})

    return json.dumps({"status": "MISS"})


@mcp.tool()
def cache_store(query: str, response: str, agent: str = "") -> str:
    """Store a query-response pair in the semantic cache for future lookups.

    Args:
        query: The original query
        response: The response to cache
        agent: Optional agent ID to scope the cache
    """
    db = _get_db()
    _evict(db)
    qvec = _embed(query)
    row = db.execute("INSERT INTO cache(query, response, agent, created_at) VALUES(?,?,?,?)",
                     (query, response, agent, time.time()))
    db.execute("INSERT INTO cache_vec(id, embedding) VALUES(?,?)", (row.lastrowid, _serialize(qvec)))
    db.commit()
    return json.dumps({"status": "STORED", "id": row.lastrowid})


@mcp.tool()
def cache_stats() -> str:
    """Show cache statistics: total entries, hit counts, and storage size."""
    db = _get_db()
    total = db.execute("SELECT COUNT(*) FROM cache").fetchone()[0]
    total_hits = db.execute("SELECT COALESCE(SUM(hits), 0) FROM cache").fetchone()[0]
    oldest = db.execute("SELECT MIN(created_at) FROM cache").fetchone()[0]
    age_hours = round((time.time() - oldest) / 3600, 1) if oldest else 0
    db_size = DB_PATH.stat().st_size / 1024 if DB_PATH.exists() else 0
    return json.dumps({"entries": total, "total_hits": total_hits, "age_hours": age_hours, "db_size_kb": round(db_size, 1), "threshold": SIMILARITY_THRESHOLD, "ttl_hours": TTL_HOURS})


if __name__ == "__main__":
    mcp.run()
