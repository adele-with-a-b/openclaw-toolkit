"""Shared ColBERT late-interaction retrieval using Jina-ColBERT-v2 with disk persistence.

Usage:
    from colbert_retriever import ColBERTRetriever
    retriever = ColBERTRetriever(cache_path="/path/to/cache.npz")
    retriever.encode_documents(["doc1", "doc2"], metadata=[...])
    results = retriever.search("query", top_k=5)
"""

import os, json, hashlib, torch, numpy as np
from pathlib import Path
from transformers import AutoModel, AutoTokenizer

MODEL_ID = os.environ.get("COLBERT_MODEL", "jinaai/jina-colbert-v2")
MAX_QUERY_LEN = int(os.environ.get("COLBERT_MAX_QUERY_LEN", "64"))
MAX_DOC_LEN = int(os.environ.get("COLBERT_MAX_DOC_LEN", "256"))

_model = None
_tokenizer = None


def _load():
    global _model, _tokenizer
    if _model is None:
        _tokenizer = AutoTokenizer.from_pretrained(MODEL_ID, trust_remote_code=True)
        _model = AutoModel.from_pretrained(MODEL_ID, trust_remote_code=True)
        _model.eval()
    return _model, _tokenizer


def encode(texts, max_length, is_query=False):
    """Encode texts into per-token embeddings. Returns list of numpy arrays, each (num_tokens, dim)."""
    model, tokenizer = _load()
    prefix = "query: " if is_query else "document: "
    prefixed = [prefix + t for t in texts]
    inputs = tokenizer(prefixed, return_tensors="pt", padding=True, truncation=True, max_length=max_length)
    with torch.no_grad():
        out = model(**inputs)
    mask = inputs["attention_mask"].unsqueeze(-1)
    embeddings = out.last_hidden_state * mask
    norms = embeddings.norm(dim=-1, keepdim=True).clamp(min=1e-8)
    embeddings = embeddings / norms
    result = []
    for i in range(len(texts)):
        length = inputs["attention_mask"][i].sum().item()
        result.append(embeddings[i, :length].numpy())
    return result


def maxsim_score(query_emb, doc_emb):
    """ColBERT MaxSim: for each query token, find max similarity to any doc token, then sum."""
    sim = query_emb @ doc_emb.T
    return sim.max(axis=1).sum()


class ColBERTRetriever:
    """ColBERT retriever with optional disk persistence."""

    def __init__(self, cache_path=None):
        self._doc_embeddings = []  # list of (metadata, numpy_array)
        self._cache_path = Path(cache_path) if cache_path else None

    def _content_hash(self, texts):
        h = hashlib.md5()
        for t in texts:
            h.update(t.encode())
        return h.hexdigest()

    def _try_load_cache(self, content_hash):
        if not self._cache_path or not self._cache_path.exists():
            return False
        try:
            data = np.load(self._cache_path, allow_pickle=True)
            if data["content_hash"].item() != content_hash:
                return False
            meta_list = json.loads(data["metadata"].item())
            emb_list = [data[f"emb_{i}"] for i in range(len(meta_list))]
            self._doc_embeddings = list(zip(meta_list, emb_list))
            return True
        except Exception:
            return False

    def _save_cache(self, content_hash):
        if not self._cache_path:
            return
        save_dict = {
            "content_hash": np.array(content_hash),
            "metadata": np.array(json.dumps([m for m, _ in self._doc_embeddings])),
        }
        for i, (_, emb) in enumerate(self._doc_embeddings):
            save_dict[f"emb_{i}"] = emb
        self._cache_path.parent.mkdir(parents=True, exist_ok=True)
        np.savez(self._cache_path, **save_dict)

    def encode_documents(self, texts, metadata=None):
        """Encode and store document embeddings. Loads from cache if content unchanged."""
        metadata = metadata or [{} for _ in texts]
        content_hash = self._content_hash(texts)

        if self._try_load_cache(content_hash):
            return  # loaded from disk

        batch_size = 16
        for i in range(0, len(texts), batch_size):
            batch_texts = texts[i:i + batch_size]
            batch_meta = metadata[i:i + batch_size]
            embs = encode(batch_texts, MAX_DOC_LEN, is_query=False)
            for meta, emb in zip(batch_meta, embs):
                self._doc_embeddings.append((meta, emb))

        self._save_cache(content_hash)

    def search(self, query, top_k=8):
        """Search documents by MaxSim scoring."""
        if not self._doc_embeddings:
            return []
        q_emb = encode([query], MAX_QUERY_LEN, is_query=True)[0]
        scored = []
        for meta, doc_emb in self._doc_embeddings:
            score = maxsim_score(q_emb, doc_emb)
            scored.append((float(score), meta))
        scored.sort(key=lambda x: -x[0])
        return scored[:top_k]

    def clear(self):
        self._doc_embeddings = []

    @property
    def count(self):
        return len(self._doc_embeddings)
