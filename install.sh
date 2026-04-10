#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
VENV_DIR="$HOME/.openclaw/toolkit-venv"
SKILLS_DIR="$HOME/.openclaw/skills"
MCP_SERVERS_DIR="$HOME/.openclaw"

GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m'

info()  { echo -e "${GREEN}✓${NC} $1"; }
warn()  { echo -e "${YELLOW}⚠${NC} $1"; }
error() { echo -e "${RED}✗${NC} $1"; exit 1; }

echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "  OpenClaw Toolkit Installer"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo

# --- Preflight checks ---
command -v openclaw >/dev/null 2>&1 || error "openclaw not found. Install OpenClaw first: https://docs.openclaw.ai"
command -v python3 >/dev/null 2>&1 || error "python3 not found."
command -v ollama >/dev/null 2>&1 || warn "ollama not found. MCP servers need Ollama with nomic-embed-text for embeddings."

# --- Check Ollama model ---
if command -v ollama >/dev/null 2>&1; then
    if ! ollama list 2>/dev/null | grep -q "nomic-embed-text"; then
        echo "Pulling nomic-embed-text embedding model..."
        ollama pull nomic-embed-text
    fi
    info "nomic-embed-text available"
fi

# --- Check SearXNG (needed for deep-search) ---
if curl -sf "http://localhost:8888/search?q=test&format=json" >/dev/null 2>&1; then
    info "SearXNG running on port 8888"
    SEARXNG_URL="http://localhost:8888"
else
    warn "SearXNG not detected on port 8888. deep-search requires SearXNG."
    echo "  Install: docker run -d --name searxng -p 8888:8080 searxng/searxng:latest"
    read -e -p "  SearXNG URL (or press Enter to skip deep-search): " SEARXNG_URL
    SEARXNG_URL="${SEARXNG_URL:-}"
fi

# --- Python venv ---
echo
echo "Setting up Python environment..."
if [ ! -d "$VENV_DIR" ]; then
    python3 -m venv "$VENV_DIR"
fi
"$VENV_DIR/bin/pip" install -q -r "$SCRIPT_DIR/requirements.txt"
info "Python venv ready at $VENV_DIR"

# --- Copy MCP servers ---
echo
echo "Installing MCP servers..."
cp "$SCRIPT_DIR/mcp-servers/deep-search/server.py" "$MCP_SERVERS_DIR/deep-search-server.py"
cp "$SCRIPT_DIR/mcp-servers/rag-docs/server.py" "$MCP_SERVERS_DIR/rag-docs-server.py"
info "MCP servers installed"

# --- Install shared skills ---
echo
echo "Installing shared skills..."
for skill_dir in "$SCRIPT_DIR"/skills/*/; do
    skill_name="$(basename "$skill_dir")"
    mkdir -p "$SKILLS_DIR/$skill_name"
    cp "$skill_dir/SKILL.md" "$SKILLS_DIR/$skill_name/SKILL.md"
    info "Skill: $skill_name"
done

# --- Register MCP servers in OpenClaw ---
echo
echo "Registering MCP servers..."

PYTHON="$VENV_DIR/bin/python3"
OLLAMA_URL="${OLLAMA_URL:-http://localhost:11434}"

# RAG docs server
read -e -p "Path to docs directory for RAG search [~/.openclaw/workspace/docs]: " DOCS_DIR
DOCS_DIR="${DOCS_DIR:-$HOME/.openclaw/workspace/docs}"
DOCS_DIR="${DOCS_DIR/#\~/$HOME}"

if [ -d "$DOCS_DIR" ]; then
    openclaw mcp set rag-docs "{\"command\":\"$PYTHON\",\"args\":[\"$MCP_SERVERS_DIR/rag-docs-server.py\"],\"env\":{\"RAG_DOCS_DIR\":\"$DOCS_DIR\",\"RAG_DB_PATH\":\"$HOME/.openclaw/rag-docs.db\",\"OLLAMA_URL\":\"$OLLAMA_URL\"}}"
    info "rag-docs MCP registered"
else
    warn "Docs directory not found: $DOCS_DIR — skipping rag-docs MCP"
fi

# Deep search server
if [ -n "$SEARXNG_URL" ]; then
    openclaw mcp set deep-search "{\"command\":\"$PYTHON\",\"args\":[\"$MCP_SERVERS_DIR/deep-search-server.py\"],\"env\":{\"SEARXNG_URL\":\"$SEARXNG_URL\",\"OLLAMA_URL\":\"$OLLAMA_URL\"}}"
    info "deep-search MCP registered"
else
    warn "Skipping deep-search MCP (no SearXNG)"
fi

# --- Optional: create openclaw-expert agent ---
echo
read -p "Create an openclaw-expert agent? [y/N]: " CREATE_AGENT
if [[ "$CREATE_AGENT" =~ ^[Yy]$ ]]; then
    WORKSPACE="$HOME/.openclaw/workspace-openclaw-expert"
    mkdir -p "$WORKSPACE/skills/mcp-setup"
    cp "$SCRIPT_DIR/agents/openclaw-expert/AGENTS.md" "$WORKSPACE/AGENTS.md"
    cp "$SCRIPT_DIR/skills/mcp-setup/SKILL.md" "$WORKSPACE/skills/mcp-setup/SKILL.md"

    if ! openclaw config get agents.list 2>&1 | grep -q "openclaw-expert"; then
        openclaw agents add openclaw-expert --workspace "$WORKSPACE" --non-interactive 2>/dev/null || warn "Agent may already exist"
    fi
    info "openclaw-expert agent ready"
fi

# --- Restart gateway ---
echo
openclaw gateway restart 2>/dev/null && info "Gateway restarted" || warn "Could not restart gateway"

echo
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "  Installation complete!"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo
echo "Installed:"
echo "  • deep-search MCP  — semantic web research across multiple pages"
echo "  • rag-docs MCP     — RAG search over local documentation"
echo "  • user-preferences — shared behavioral rules for all agents"
echo "  • mcp-setup        — MCP server setup guide skill"
echo
echo "Test it:"
echo "  mcporter list --schema"
echo "  mcporter call deep-search.deep_search query=\"your question here\""
echo
