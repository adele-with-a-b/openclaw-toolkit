---
name: mcp_setup
description: Set up, test, and troubleshoot MCP servers in OpenClaw. Covers mcporter, stdio/HTTP transports, Python SDK, and common pitfalls.
---

# MCP Server Setup Guide

## The Right Way to Set Up an MCP Server

### Step 1: Register with mcporter (test first, always)

mcporter is the MCP server manager. Always register and test here BEFORE adding to OpenClaw config.

Stdio server (local process):
  mcporter config add NAME --command "BINARY" --arg "ARG1" --arg "ARG2" --env "KEY=value" --scope home

HTTP/SSE server (remote):
  mcporter config add NAME --url "https://mcp.example.com" --scope home

### Step 2: Verify the server works

  mcporter list NAME --schema       # Shows tools, confirms connection
  mcporter call NAME.TOOL key=value # Call a tool directly to test

If mcporter list --schema shows "offline" or "timed out", the server is broken. Fix it before proceeding.

### Step 3: Add to OpenClaw config

Stdio:
  openclaw mcp set NAME '{"command":"BINARY","args":["ARG1"],"env":{"KEY":"value"}}'

HTTP:
  openclaw mcp set NAME '{"url":"https://mcp.example.com"}'

Then restart:
  openclaw gateway restart

### Step 4: Verify in OpenClaw

Check logs for connection errors:
  grep "NAME\|bundle-mcp" /tmp/openclaw/openclaw-$(date +%Y-%m-%d).log | tail -10

Test via agent:
  openclaw agent --agent AGENT_ID -m "Use the TOOL tool to ..."

## Writing Python MCP Servers

CRITICAL: Use the official MCP Python SDK. Do NOT hand-roll the stdio protocol.

  from mcp.server.fastmcp import FastMCP

  mcp = FastMCP("my-server")

  @mcp.tool()
  def my_tool(query: str) -> str:
      """Tool description shown to the agent."""
      return "result"

  if __name__ == "__main__":
      mcp.run()

Install the SDK: pip install mcp

The SDK handles all stdio framing, JSON-RPC, initialization handshake, and capability negotiation. Hand-rolling the protocol WILL fail — OpenClaw's MCP client is strict about protocol compliance.

## Common Pitfalls

1. 30-second connection timeout: The server must complete the MCP handshake within 30s. Do NOT do heavy work (indexing, model loading) before the handshake. Defer expensive initialization to the first tool call using lazy loading.

2. Wrong binary path: The gateway's PATH differs from your shell. Always use absolute paths for the command, or use uvx/npx which resolve via the system PATH.

3. Python stdout buffering: If writing a custom server without the SDK, Python buffers stdout by default. Use python3 -u or PYTHONUNBUFFERED=1. The SDK handles this automatically.

4. npm package not found: Many MCP server package names have changed. Test with npx -y PACKAGE in your terminal first before registering.

5. Session locks: If a previous agent run crashed, stale .lock files in ~/.openclaw/agents/ID/sessions/ can block new runs. Remove them manually.

6. Config reload deferred: After openclaw mcp set, the gateway may defer the restart if active runs exist. Check logs for "deferring until N task run(s) complete". Force with openclaw gateway restart.

7. Do NOT use hand-rolled JSON-RPC over stdio: The MCP protocol has subtle requirements around Content-Length framing, \r\n line endings, and initialization sequencing. The official SDK (Python: mcp, Node: @modelcontextprotocol/sdk) handles all of this. Every hand-rolled implementation we tested failed with connection timeouts.

## Known Working Servers

Time (Python, via uvx, no API key needed):
  mcporter config add mcp-time --command "uvx" --arg "mcp-server-time" --scope home

OpenClaw docs RAG (custom, local Python with FastMCP SDK):
  mcporter config add openclaw-docs-rag \
    --command "/PATH/TO/venv/bin/python3" \
    --arg "/PATH/TO/server.py" \
    --env "KEY=value" \
    --scope home

## mcporter Commands Reference

  mcporter list                      # List all servers
  mcporter list NAME --schema        # Show server tools and schemas
  mcporter call SERVER.TOOL k=v      # Call a tool directly
  mcporter config add NAME ...       # Add a server
  mcporter config remove NAME        # Remove a server
  mcporter config get NAME           # Show server config
  mcporter config list               # List all config entries
  mcporter auth NAME                 # Complete OAuth for a server
  mcporter daemon start|stop|status  # Manage keep-alive daemon

## OpenClaw MCP Config Reference

  openclaw mcp list                  # List saved MCP servers
  openclaw mcp show [name]           # Show server config
  openclaw mcp set NAME JSON         # Save a server definition
  openclaw mcp unset NAME            # Remove a server

Config lives at mcp.servers in ~/.openclaw/openclaw.json.

Stdio transport fields: command, args, env, cwd/workingDirectory
HTTP transport fields: url, headers, connectionTimeoutMs
Streamable HTTP: url, transport: "streamable-http", headers, connectionTimeoutMs
