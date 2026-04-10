#!/usr/bin/env python3
"""Calibrate semantic cache threshold for nomic-embed-text via sqlite-vec cosine distance."""

import requests, struct, sqlite3, json

OLLAMA_URL = "http://localhost:11434"

# Same intent pairs (should be cache HITs)
SAME_INTENT = [
    ("best PETG-CF settings for Bambu Lab H2C", "recommended PETG-CF print settings Bambu H2C"),
    ("how to configure web search in openclaw", "openclaw web search setup"),
    ("what is the weather in New York", "NYC weather right now"),
    ("how do I restart the openclaw gateway", "restart openclaw gateway"),
    ("TPU 95A stringing fix bambu printer", "how to reduce stringing with TPU 95A on bambu lab"),
    ("what MCP servers are configured", "list my MCP servers"),
    ("how to add a new agent in openclaw", "openclaw add agent setup"),
    ("BrickLayers post processing script settings", "bricklayers gcode post processor configuration"),
    ("delta flight DL735 status sunday", "DL735 flight info this sunday"),
    ("how to enable dreaming in openclaw", "turn on openclaw dreaming feature"),
    ("ASA vs PETG for outdoor parts", "should I use ASA or PETG outdoors"),
    ("ollama nomic-embed-text embedding model", "nomic embed text model for ollama"),
    ("how to set up SearXNG with docker", "install searxng docker container"),
    ("what is the build volume of bambu H2C", "bambu lab H2C print bed size"),
    ("configure telegram bot for openclaw", "openclaw telegram channel setup"),
    ("best infill percentage for structural parts", "what infill should I use for load bearing prints"),
    ("how to calibrate new filament", "filament calibration procedure"),
    ("semantic search vs keyword search", "vector search compared to BM25"),
    ("reduce LLM API costs", "how to save money on LLM token usage"),
    ("python venv setup for MCP server", "create python virtual environment for mcp"),
]

# Different intent pairs (should be cache MISSes)
DIFFERENT_INTENT = [
    ("best PETG-CF settings for Bambu Lab H2C", "how to configure MCP servers in openclaw"),
    ("what is the weather in New York", "how to add a new agent in openclaw"),
    ("TPU 95A stringing fix", "delta flight DL735 status"),
    ("how to restart the openclaw gateway", "ASA vs PETG for outdoor parts"),
    ("BrickLayers post processing script", "reduce LLM API costs"),
    ("configure telegram bot", "best infill for structural parts"),
    ("how to enable dreaming", "python venv setup"),
    ("ollama embedding model", "what is the build volume of H2C"),
    ("semantic search vs keyword search", "how to calibrate new filament"),
    ("SearXNG docker setup", "flight status lookup"),
    ("openclaw web search configuration", "TPU shore hardness scale"),
    ("bambu studio slicer profiles", "model context protocol advanced patterns"),
    ("how to print with nylon", "openclaw session isolation per channel"),
    ("3d scanner matter and form API", "prompt caching anthropic bedrock"),
    ("EUC power pad design TPU", "hybrid search BM25 vector reranking"),
    ("tri bike BTA mount bolt pattern", "openclaw heartbeat configuration"),
    ("fusion 360 API script validation", "telegram topic routing agent"),
    ("bed adhesion tall parts brim", "LLM routing cascade speculative decoding"),
    ("patched bambu studio build install", "openweathermap MCP server imperial units"),
    ("git email commit configuration", "agentic RAG corrective adaptive retrieval"),
]


def embed(text):
    r = requests.post(f"{OLLAMA_URL}/api/embed", json={"model": "nomic-embed-text", "input": text})
    r.raise_for_status()
    return r.json()["embeddings"][0]


def cosine_distance_manual(a, b):
    """Compute cosine distance the same way sqlite-vec does."""
    dot = sum(x * y for x, y in zip(a, b))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(x * x for x in b) ** 0.5
    cosine_sim = dot / (na * nb) if na and nb else 0.0
    return 1 - cosine_sim  # cosine distance


print("Embedding all queries...")
same_distances = []
for q1, q2 in SAME_INTENT:
    d = cosine_distance_manual(embed(q1), embed(q2))
    same_distances.append((d, q1, q2))
    print(f"  SAME  dist={d:.4f} sim={1-d:.4f} | {q1[:40]} ↔ {q2[:40]}")

diff_distances = []
for q1, q2 in DIFFERENT_INTENT:
    d = cosine_distance_manual(embed(q1), embed(q2))
    diff_distances.append((d, q1, q2))
    print(f"  DIFF  dist={d:.4f} sim={1-d:.4f} | {q1[:40]} ↔ {q2[:40]}")

same_dists = [d for d, _, _ in same_distances]
diff_dists = [d for d, _, _ in diff_distances]

print("\n" + "=" * 60)
print("SAME INTENT distances (lower = more similar):")
print(f"  min={min(same_dists):.4f} max={max(same_dists):.4f} mean={sum(same_dists)/len(same_dists):.4f}")
print(f"  as similarity: min={1-max(same_dists):.4f} max={1-min(same_dists):.4f} mean={1-sum(same_dists)/len(same_dists):.4f}")

print("\nDIFFERENT INTENT distances:")
print(f"  min={min(diff_dists):.4f} max={max(diff_dists):.4f} mean={sum(diff_dists)/len(diff_dists):.4f}")
print(f"  as similarity: min={1-max(diff_dists):.4f} max={1-min(diff_dists):.4f} mean={1-sum(diff_dists)/len(diff_dists):.4f}")

# Find optimal threshold (maximize separation)
print("\n" + "=" * 60)
print("THRESHOLD ANALYSIS (distance-based):")
print(f"{'Threshold':>10} {'TP':>4} {'FP':>4} {'TN':>4} {'FN':>4} {'Precision':>10} {'Recall':>8} {'F1':>8}")
best_f1, best_thresh = 0, 0
for t_int in range(10, 80):
    t = t_int / 100.0  # distance threshold: below = HIT
    tp = sum(1 for d in same_dists if d <= t)
    fn = sum(1 for d in same_dists if d > t)
    fp = sum(1 for d in diff_dists if d <= t)
    tn = sum(1 for d in diff_dists if d > t)
    precision = tp / (tp + fp) if (tp + fp) > 0 else 0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0
    if f1 > best_f1:
        best_f1, best_thresh = f1, t
    if t_int % 5 == 0:
        print(f"{t:>10.2f} {tp:>4} {fp:>4} {tn:>4} {fn:>4} {precision:>10.3f} {recall:>8.3f} {f1:>8.3f}")

print(f"\nBEST THRESHOLD (distance): {best_thresh:.2f}")
print(f"  As similarity (1-distance): {1-best_thresh:.2f}")
print(f"  F1: {best_f1:.3f}")

# Show edge cases
print("\n" + "=" * 60)
print("HARDEST SAME-INTENT pairs (highest distance):")
for d, q1, q2 in sorted(same_distances, key=lambda x: -x[0])[:5]:
    print(f"  dist={d:.4f} | {q1[:50]} ↔ {q2[:50]}")

print("\nHARDEST DIFFERENT-INTENT pairs (lowest distance):")
for d, q1, q2 in sorted(diff_distances, key=lambda x: x[0])[:5]:
    print(f"  dist={d:.4f} | {q1[:50]} ↔ {q2[:50]}")
