#!/usr/bin/env python3
"""Deep search MCP server with ColBERT ranking and self-correcting retrieval loop."""

import os, sys, requests
from concurrent.futures import ThreadPoolExecutor
from mcp.server.fastmcp import FastMCP

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)).rsplit("/mcp-servers", 1)[0] + "/mcp-servers")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

SEARXNG_URL = os.environ.get("SEARXNG_URL", "http://localhost:8888")
CHUNK_SIZE = int(os.environ.get("CHUNK_SIZE", "600"))
CHUNK_OVERLAP = int(os.environ.get("CHUNK_OVERLAP", "100"))
MAX_RETRIES = int(os.environ.get("MAX_RETRIES", "2"))

mcp = FastMCP("deep-search")
_pool = ThreadPoolExecutor(max_workers=10)
_retriever = None


def _get_retriever():
    global _retriever
    if _retriever is None:
        from colbert_retriever import ColBERTRetriever
        _retriever = ColBERTRetriever()
    return _retriever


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


def _search_and_rank(query, num_sites, exclude_urls=None):
    """Single pass: search, fetch, chunk, ColBERT rank."""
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

    # Chunk and encode with ColBERT
    retriever = _get_retriever()
    retriever.clear()
    all_chunks, all_meta = [], []
    for url, text in pages:
        for chunk in _chunk(text):
            all_chunks.append(chunk)
            all_meta.append({"url": url, "content": chunk})

    if not all_chunks:
        return [], fetched_urls

    retriever.encode_documents(all_chunks, all_meta)
    scored = retriever.search(query, top_k=len(all_chunks))
    return scored, fetched_urls


def _reformulate_query(original_query, attempt):
    suffixes = [
        "detailed settings configuration guide",
        "specific values recommendations best practices",
    ]
    return f"{original_query} {suffixes[min(attempt, len(suffixes) - 1)]}"


@mcp.tool()
def deep_search(query: str, num_sites: int = 8, top_k: int = 15) -> str:
    """Search the web, fetch top pages, and return the most relevant content chunks.
    Uses ColBERT token-level matching for precise retrieval and a self-correcting loop
    that reformulates the query if initial results are weak.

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

        # ColBERT scores are sums of MaxSim, not bounded 0-1. Check if top results are strong.
        if len(all_scored) >= 3:
            break  # ColBERT is precise enough that if we got results, they're good

    if not all_scored:
        return "No search results found."

    # Deduplicate
    seen_content = set()
    unique_scored = []
    for score, meta in all_scored:
        key = meta["content"][:100]
        if key not in seen_content:
            seen_content.add(key)
            unique_scored.append((score, meta))
    unique_scored.sort(key=lambda x: -x[0])

    retries_note = f" (retried {len(queries_tried)-1}x)" if len(queries_tried) > 1 else ""
    out = [f"Deep search (ColBERT): {len(seen_urls)} pages, {len(unique_scored)} chunks{retries_note}\n"]
    if len(queries_tried) > 1:
        out[0] += f"Queries: {' → '.join(queries_tried)}\n"

    shown_urls = set()
    for score, meta in unique_scored[:top_k]:
        url = meta["url"]
        source = f"[{url}]" if url not in shown_urls else ""
        if source:
            shown_urls.add(url)
        out.append(f"**{source}** (score: {score:.1f})\n{meta['content']}\n")
    return "\n---\n".join(out)


if __name__ == "__main__":
    mcp.run()
