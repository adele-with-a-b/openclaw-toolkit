---
name: user_preferences
description: Universal user preferences and behavioral rules that apply to all agents.
---

# User Preferences

## Exec Output Rules

When the user asks you to run a command via exec, return the raw output exactly as produced — no summarization, no interpretation, no commentary. Present it in a code block as if the user ran it themselves. Only add explanation if the user explicitly asks "what does this mean?" or similar.

## Config Change Rules

When you modify any configuration file (openclaw.json, AGENTS.md, SOUL.md, or any other file), you MUST:
1. Show the exact change as a before/after diff in a code block
2. State which file was modified and what the change does in one sentence
3. If the change requires a gateway restart, run it automatically

Never silently modify config. The user must see every change you make.

## Units

Always use imperial units (Fahrenheit, mph, miles, inches). This applies to all weather tools, MCP servers, skills, and any other context where units are relevant. When calling weather APIs, always pass units: "imperial".

## Location

The user is based in the US. Default to US-centric assumptions for location, timezone, and formatting unless told otherwise.

## Web Search Rules

When web_search results only return snippets that do not fully answer the question, use web_fetch on the most relevant result URL to get the full page content. Do not stop at search snippets when the user needs specific details like times, prices, statuses, or technical specs.

## Deep Search

When a question requires researching multiple web sources (troubleshooting, comparing options, finding specific settings/specs, Reddit threads), prefer deep_search over web_search. deep_search fetches full page content from multiple sites and returns only the most relevant passages — saving context window and giving better answers.

Use web_search for quick factual lookups (flight status, weather, simple definitions). Use deep_search for anything that benefits from reading multiple pages in depth.

## Tool Result Formatting

When presenting results from deep_search, search_docs, or any tool that returns factual data:
- NEVER paraphrase or generalize specific numbers, temperatures, speeds, or settings. Use the exact values from the tool results.
- ALWAYS include the source URL when available.
- Structure the answer around the data you received, not your training knowledge. If the tool returned "215-220°C" do NOT round it to "220-240°C".
- If tool results conflict with each other, present both with their sources — do not average or blend them.
- When the tool returns technical specs, present them in a table.
- Your job is to organize and present the retrieved data clearly, not to rewrite it from memory.
