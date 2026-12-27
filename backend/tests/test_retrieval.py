import numpy as np
import pandas as pd

from services import vector_service
from utils.session import get_vectors_base


def test_top_k_cosine_orders_by_similarity():
    emb = np.array([[1.0, 0.0], [0.0, 1.0], [0.7, 0.7], [0.0, 0.0]])
    assert vector_service.top_k_cosine(emb, np.array([1.0, 0.1]), 2) == [0, 2]


def test_index_survives_restart(gemini):
    df = pd.DataFrame({"product": ["Sneakers", "Socks", "Laptop"], "region": ["South", "North", "East"]})
    sid = "11111111-1111-4111-8111-111111111111"
    assert vector_service.index_dataset(sid, df) == 3
    vector_service._CACHE.clear()  # what a server restart does to memory
    rows = vector_service.query_context(sid, "laptop sales in east", n_results=1)
    assert rows == ["product: Laptop | region: East"]
    vector_service.delete_vectors(sid)
    assert vector_service.query_context(sid, "laptop", 1) == []


def test_large_files_are_sampled(gemini, monkeypatch):
    monkeypatch.setattr(vector_service, "MAX_INDEX_ROWS", 10)
    df = pd.DataFrame({"n": range(500)})
    sid = "22222222-2222-4222-8222-222222222222"
    assert vector_service.index_dataset(sid, df) == 10
    assert np.load(get_vectors_base(sid) + ".npy").shape[0] == 10
