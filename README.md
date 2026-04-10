# OpenClaw Toolkit

A collection of MCP servers, skills, and agent templates for [OpenClaw](https://docs.openclaw.ai) — built to make your agents smarter without burning tokens.

## What's Inside

### MCP Servers

**deep-search** — Semantic web research that reads pages so your agent doesn't have to.
- Searches via SearXNG, fetches top N pages in parallel
- Chunks content and embeds with Ollama (nomic-embed-text)
- Returns only the most relevant passages ranked by cosine similarity
- One query analyzes 8+ pages but returns ~3-5K tokens instead of 100K+

**rag-docs** — RAG search over local markdown documentation.
- Indexes a directory of `.md` files into sqlite-vec on first use
- Semantic search via Ollama embeddings
- Designed for the OpenClaw docs but works with any markdown corpus

### Skills

**user-preferences** — Shared behavioral rules loaded by all agents:
- Raw exec output (no summarization)
- Config change diffs (show before/after)
- Imperial units default
- Web search → web fetch chaining
- Deep search guidance (when to use it vs simple search)
- Tool result formatting (preserve exact numbers, use tables, cite sources)

**mcp-setup** — Guide for setting up MCP servers in OpenClaw:
- mcporter-first workflow (test before registering)
- Official MCP Python SDK requirement (FastMCP)
- Common pitfalls (30s timeout, PATH issues, stdout buffering)
- Command reference for mcporter and openclaw mcp

### Agent Templates

**openclaw-expert** — An OpenClaw troubleshooting agent that searches docs before answering. Includes environment reference, search-first behavior rules, and skills path configuration.

## Requirements

- [OpenClaw](https://docs.openclaw.ai) installed and running
- [Ollama](https://ollama.ai) with `nomic-embed-text` model
- [SearXNG](https://docs.searxng.org) for deep-search (optional but recommended)
- Python 3.10+

### SearXNG Quick Setup

```bash
docker run -d --name searxng -p 8888:8080 searxng/searxng:latest
```

## Install

```bash
git clone https://github.com/yourusername/openclaw-toolkit.git
cd openclaw-toolkit
./install.sh
```

The installer:
1. Creates a Python venv at `~/.openclaw/toolkit-venv/`
2. Installs MCP server dependencies (mcp, requests, sqlite-vec)
3. Copies shared skills to `~/.openclaw/skills/`
4. Registers MCP servers via `openclaw mcp set`
5. Optionally creates an openclaw-expert agent
6. Restarts the gateway

## Manual Setup

If you prefer to install components individually:

### Deep Search MCP

```bash
openclaw mcp set deep-search '{"command":"/path/to/venv/bin/python3","args":["/path/to/deep-search-server.py"],"env":{"SEARXNG_URL":"http://localhost:8888","OLLAMA_URL":"http://localhost:11434"}}'
```

### RAG Docs MCP

```bash
openclaw mcp set rag-docs '{"command":"/path/to/venv/bin/python3","args":["/path/to/rag-docs-server.py"],"env":{"RAG_DOCS_DIR":"/path/to/docs","RAG_DB_PATH":"~/.openclaw/rag-docs.db","OLLAMA_URL":"http://localhost:11434"}}'
```

### Skills

Copy any skill directory to `~/.openclaw/skills/`:

```bash
cp -r skills/user-preferences ~/.openclaw/skills/
```

## Testing

Verify MCP servers are working:

```bash
mcporter list --schema
mcporter call deep-search.deep_search query="your question here" num_sites=3 top_k=5
mcporter call rag-docs.search_docs query="how to configure web search"
```

## Configuration

All MCP servers use environment variables with sensible defaults:

| Variable | Default | Description |
|---|---|---|
| `SEARXNG_URL` | `http://localhost:8888` | SearXNG instance URL |
| `OLLAMA_URL` | `http://localhost:11434` | Ollama API URL |
| `EMBED_MODEL` | `nomic-embed-text` | Embedding model name |
| `RAG_DOCS_DIR` | `~/.openclaw/workspace-openclaw-expert/docs` | Docs directory for RAG |
| `RAG_DB_PATH` | `~/.openclaw/rag-docs.db` | SQLite database path |
| `CHUNK_SIZE` | `600` (deep-search) / `800` (rag-docs) | Characters per chunk |
| `CHUNK_OVERLAP` | `100` (deep-search) / `200` (rag-docs) | Overlap between chunks |

## How Deep Search Saves Tokens

Traditional approach: agent calls `web_search` (snippets only) → calls `web_fetch` on 3 pages → 100K+ tokens in context → expensive on pay-per-token providers.

Deep search approach: agent calls `deep_search` → server fetches 8 pages, embeds locally, returns 15 relevant chunks → ~3-5K tokens in context → 95% reduction.

The savings are most significant on OpenRouter, Anthropic API, or any pay-per-token provider. On local models (Ollama), it still helps by keeping the context window small for better response quality.

## License

MIT
