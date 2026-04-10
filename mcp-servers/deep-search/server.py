#!/usr/bin/env python3
"""Deep search MCP server — fetches multiple pages, embeds with nomic-embed-text, returns top relevant chunks."""

import os, struct, asyncio, requests
from concurrent.futures import ThreadPoolExecutor
from mcp.server.fastmcp import FastMCP

SEARXNG_URL = os.environ.get("SEARXNG_URL", "http://localhost:8888")
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
EMBED_MODEL = os.environ.get("EMBED_MODEL", "nomic-embed-text")
CHUNK_SIZE = int(os.environ.get("CHUNK_SIZE", "600"))
CHUNK_OVERLAP = int(os.environ.get("CHUNK_OVERLAP", "100"))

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


@mcp.tool()
def deep_search(query: str, num_sites: int = 8, top_k: int = 15) -> str:
    """Search the web, fetch top pages, and return only the most relevant content chunks.

    Use this for research questions that need information from multiple web sources.
    Much more thorough than a simple web search — reads full page content and finds
    the most relevant passages using semantic matching.

    Args:
        query: The search query
        num_sites: Number of sites to fetch and analyze (default 8, max 15)
        top_k: Number of relevant chunks to return (default 15, max 30)
    """
    num_sites = min(num_sites, 15)
    top_k = min(top_k, 30)

    # Search
    r = requests.get(f"{SEARXNG_URL}/search", params={"q": query, "format": "json", "engines": "google,bing,duckduckgo"}, timeout=15)
    r.raise_for_status()
    urls = [res["url"] for res in r.json().get("results", [])[:num_sites]]
    if not urls:
        return "No search results found."

    # Fetch pages in parallel
    results = list(_pool.map(_fetch_page, urls))
    pages = [(url, text) for url, text in results if len(text) > 100]
    if not pages:
        return "Could not fetch any pages from search results."

    # Chunk all pages
    all_chunks = []
    for url, text in pages:
        for chunk in _chunk(text):
            all_chunks.append((url, chunk))
    if not all_chunks:
        return "No usable content found in fetched pages."

    # Embed query + all chunks in one batch
    texts = [query] + [c[1] for c in all_chunks]
    embeddings = _embed(texts)
    q_emb = embeddings[0]
    chunk_embs = embeddings[1:]

    # Rank by cosine similarity
    scored = []
    for i, (url, chunk) in enumerate(all_chunks):
        score = _cosine(q_emb, chunk_embs[i])
        scored.append((score, url, chunk))
    scored.sort(key=lambda x: -x[0])

    # Return top-K
    out = [f"Deep search: {len(pages)} pages fetched, {len(all_chunks)} chunks analyzed\n"]
    seen_urls = set()
    for score, url, chunk in scored[:top_k]:
        source = f"[{url}]" if url not in seen_urls else ""
        if source:
            seen_urls.add(url)
        out.append(f"**{source}** (relevance: {score:.3f})\n{chunk}\n")
    return "\n---\n".join(out)


if __name__ == "__main__":
    mcp.run()
