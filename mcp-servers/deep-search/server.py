#!/usr/bin/env python3
"""Deep search MCP server with self-correcting retrieval loop."""

import os, requests
from concurrent.futures import ThreadPoolExecutor
from mcp.server.fastmcp import FastMCP

SEARXNG_URL = os.environ.get("SEARXNG_URL", "http://localhost:8888")
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
EMBED_MODEL = os.environ.get("EMBED_MODEL", "nomic-embed-text")
CHUNK_SIZE = int(os.environ.get("CHUNK_SIZE", "600"))
CHUNK_OVERLAP = int(os.environ.get("CHUNK_OVERLAP", "100"))
MIN_RELEVANCE = float(os.environ.get("MIN_RELEVANCE", "0.45"))
MIN_GOOD_CHUNKS = int(os.environ.get("MIN_GOOD_CHUNKS", "3"))
MAX_RETRIES = int(os.environ.get("MAX_RETRIES", "2"))

mcp = FastMCP("deep-search")
_pool = ThreadPoolExecutor(max_workers=10)


def _embed(texts):
    r = requests.post(f"{OLLAMA_URL}/api/embed", json={"model": EMBED_MODEL, "input": texts}, timeout=60)
    r.raise_for_status()
    return r.json()["embeddings"]


def _fetch_page(url):
    try:
        r = requests.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
        r.raise_for_status()
        from html.parser import HTMLParser
        class TextExtractor(HTMLParser):
            def __init__(self):
                super().__init__()
                self.parts, self._skip = [], False
                self._skip_tags = {"script", "style", "noscript", "nav", "header", "footer"}
            def handle_starttag(self, tag, _):
                if tag in self._skip_tags: self._skip = True
            def handle_endtag(self, tag):
                if tag in self._skip_tags: self._skip = False
            def handle_data(self, data):
                if not self._skip:
                    t = data.strip()
                    if t: self.parts.append(t)
        p = TextExtractor()
        p.feed(r.text)
        return url, " ".join(p.parts)
    except Exception:
        return url, ""


def _chunk(text):
    chunks, start = [], 0
    while start < len(text):
        c = text[start:start + CHUNK_SIZE]
        if c.strip():
            chunks.append(c)
        start += CHUNK_SIZE - CHUNK_OVERLAP
    return chunks


def _cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(x * x for x in b) ** 0.5
    return dot / (na * nb) if na and nb else 0.0


def _search_and_rank(query, num_sites, exclude_urls=None):
    """Single pass: search, fetch, chunk, embed, rank. Returns scored chunks."""
    exclude_urls = exclude_urls or set()
    r = requests.get(f"{SEARXNG_URL}/search", params={"q": query, "format": "json", "engines": "google,bing,duckduckgo"}, timeout=15)
    r.raise_for_status()
    urls = [res["url"] for res in r.json().get("results", []) if res["url"] not in exclude_urls][:num_sites]
    if not urls:
        return [], set()

    results = list(_pool.map(_fetch_page, urls))
    pages = [(url, text) for url, text in results if len(text) > 100]
    fetched_urls = {url for url, _ in pages}
    if not pages:
        return [], fetched_urls

    all_chunks = []
    for url, text in pages:
        for chunk in _chunk(text):
            all_chunks.append((url, chunk))
    if not all_chunks:
        return [], fetched_urls

    texts = [query] + [c[1] for c in all_chunks]
    embeddings = _embed(texts)
    q_emb = embeddings[0]

    scored = []
    for i, (url, chunk) in enumerate(all_chunks):
        score = _cosine(q_emb, embeddings[i + 1])
        scored.append((score, url, chunk))
    scored.sort(key=lambda x: -x[0])
    return scored, fetched_urls


def _reformulate_query(original_query, attempt):
    """Simple query reformulation: add specificity cues."""
    suffixes = [
        "detailed settings configuration guide",
        "specific values recommendations best practices",
    ]
    return f"{original_query} {suffixes[min(attempt, len(suffixes) - 1)]}"


@mcp.tool()
def deep_search(query: str, num_sites: int = 8, top_k: int = 15) -> str:
    """Search the web, fetch top pages, and return the most relevant content chunks.
    Uses a self-correcting loop: if initial results are low-relevance, reformulates
    the query and searches again with different terms.

    Args:
        query: The search query
        num_sites: Number of sites to fetch and analyze (default 8, max 15)
        top_k: Number of relevant chunks to return (default 15, max 30)
    """
    num_sites = min(num_sites, 15)
    top_k = min(top_k, 30)

    all_scored = []
    seen_urls = set()
    queries_tried = [query]

    for attempt in range(MAX_RETRIES + 1):
        q = query if attempt == 0 else _reformulate_query(query, attempt - 1)
        if attempt > 0:
            queries_tried.append(q)

        scored, fetched_urls = _search_and_rank(q, num_sites, exclude_urls=seen_urls)
        seen_urls |= fetched_urls
        all_scored.extend(scored)

        # Check if we have enough good chunks
        good_chunks = [s for s in all_scored if s[0] >= MIN_RELEVANCE]
        if len(good_chunks) >= MIN_GOOD_CHUNKS:
            break

    if not all_scored:
        return "No search results found."

    # Deduplicate by content (same chunk from different passes)
    seen_content = set()
    unique_scored = []
    for score, url, chunk in all_scored:
        key = chunk[:100]
        if key not in seen_content:
            seen_content.add(key)
            unique_scored.append((score, url, chunk))
    unique_scored.sort(key=lambda x: -x[0])

    # Build output
    retries_note = f" (retried {len(queries_tried)-1}x)" if len(queries_tried) > 1 else ""
    out = [f"Deep search: {len(seen_urls)} pages fetched, {len(unique_scored)} chunks analyzed{retries_note}\n"]
    if len(queries_tried) > 1:
        out[0] += f"Queries: {' → '.join(queries_tried)}\n"

    shown_urls = set()
    for score, url, chunk in unique_scored[:top_k]:
        source = f"[{url}]" if url not in shown_urls else ""
        if source:
            shown_urls.add(url)
        out.append(f"**{source}** (relevance: {score:.3f})\n{chunk}\n")
    return "\n---\n".join(out)


if __name__ == "__main__":
    mcp.run()
