"""
Row-level semantic retrieval (the "R" in RAG).

Each row becomes a text document, is embedded with Gemini, and the vectors are saved next to the
session's SQLite file. At question time the question is embedded and the closest rows are found
with cosine similarity in NumPy. No external vector database is used.
"""
import json
import logging
import os
import threading

import numpy as np
import pandas as pd
import google.generativeai as genai

from utils.retry import REQUEST_OPTIONS, call_with_retry
from utils.session import get_vectors_base

logger = logging.getLogger("datalens")

EMBEDDING_MODEL = os.getenv("GEMINI_EMBEDDING_MODEL", "models/gemini-embedding-001")
# Embedding every row of a 10MB file would take thousands of API calls; a sample is enough to show
# the model what real values look like (the SQL itself still runs on the full table).
# Each row counts as one request against Gemini's per-minute embedding limit, so the default stays
# well inside the free tier; raise it with a paid key.
MAX_INDEX_ROWS = int(os.getenv("MAX_INDEX_ROWS", "80"))
EMBED_BATCH_SIZE = 50

# Cache of loaded vectors: session_id -> {"embeddings": np.ndarray, "documents": list[str]}
_CACHE: dict[str, dict] = {}
_CACHE_LOCK = threading.Lock()


def _configure():
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key or api_key == "your_gemini_api_key_here":
        raise ValueError("GEMINI_API_KEY is not configured. Please set the environment variable.")
    genai.configure(api_key=api_key)


def get_gemini_embeddings(texts: list[str], task_type: str = "retrieval_document",
                          allow_partial: bool = False) -> list[list[float]]:
    """
    Embeds texts in batches. With allow_partial, a failure after some batches succeeded returns
    the embeddings gathered so far instead of throwing them away.
    """
    _configure()
    embeddings: list[list[float]] = []
    for i in range(0, len(texts), EMBED_BATCH_SIZE):
        batch = texts[i:i + EMBED_BATCH_SIZE]
        try:
            response = call_with_retry(
                lambda: genai.embed_content(model=EMBEDDING_MODEL, content=batch, task_type=task_type,
                                           request_options=REQUEST_OPTIONS),
                "batch embedding",
            )
        except Exception:
            if allow_partial and embeddings:
                logger.warning("Embedding stopped after %d of %d rows; keeping the partial index",
                               len(embeddings), len(texts))
                return embeddings
            raise
        embeddings.extend(response["embedding"])
    return embeddings


def rows_to_documents(df: pd.DataFrame) -> list[str]:
    documents = []
    for _, row in df.iterrows():
        documents.append(" | ".join(f"{col}: {val}" for col, val in row.items() if col != "index"))
    return documents


def index_dataset(session_id: str, df: pd.DataFrame) -> int:
    """Embeds (a sample of) the rows and saves them to disk. Returns the number of rows indexed."""
    sample = df if len(df) <= MAX_INDEX_ROWS else df.sample(n=MAX_INDEX_ROWS, random_state=42)
    documents = rows_to_documents(sample)
    embeddings = np.asarray(get_gemini_embeddings(documents, allow_partial=True), dtype=np.float32)
    documents = documents[:len(embeddings)]

    base = get_vectors_base(session_id)
    np.save(base + ".npy", embeddings)
    with open(base + ".json", "w", encoding="utf-8") as f:
        json.dump(documents, f)

    with _CACHE_LOCK:
        _CACHE[session_id] = {"embeddings": embeddings, "documents": documents}
    return len(documents)


def _load_vectors(session_id: str) -> dict | None:
    with _CACHE_LOCK:
        if session_id in _CACHE:
            return _CACHE[session_id]
    base = get_vectors_base(session_id)
    if not (os.path.exists(base + ".npy") and os.path.exists(base + ".json")):
        return None
    embeddings = np.load(base + ".npy", allow_pickle=False)
    with open(base + ".json", encoding="utf-8") as f:
        documents = json.load(f)
    data = {"embeddings": embeddings, "documents": documents}
    with _CACHE_LOCK:
        _CACHE[session_id] = data
    return data


def top_k_cosine(embeddings: np.ndarray, query_embedding: np.ndarray, k: int) -> list[int]:
    """Indices of the k rows most similar to the query (cosine similarity, highest first)."""
    norms = np.linalg.norm(embeddings, axis=1) * np.linalg.norm(query_embedding)
    norms[norms == 0] = 1e-9
    similarities = embeddings @ query_embedding / norms
    return list(np.argsort(similarities)[::-1][:k])


def query_context(session_id: str, query: str, n_results: int = 5) -> list[str]:
    data = _load_vectors(session_id)
    if not data or len(data["documents"]) == 0:
        return []
    _configure()
    response = call_with_retry(
        lambda: genai.embed_content(model=EMBEDDING_MODEL, content=query, task_type="retrieval_query",
                                       request_options=REQUEST_OPTIONS),
        "query embedding",
        max_retries=2,  # keep chat responsive; without context it still works
    )
    query_embedding = np.asarray(response["embedding"], dtype=np.float32)
    return [data["documents"][i] for i in top_k_cosine(data["embeddings"], query_embedding, n_results)]


def delete_vectors(session_id: str):
    with _CACHE_LOCK:
        _CACHE.pop(session_id, None)
    base = get_vectors_base(session_id)
    for ext in (".npy", ".json"):
        try:
            os.remove(base + ext)
        except FileNotFoundError:
            pass
