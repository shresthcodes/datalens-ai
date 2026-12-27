"""
Test setup: every test run uses a throw-away data folder and a fake Gemini, so the suite needs
no API key, no network and never touches real uploads.
"""
import hashlib
import os
import sys
import tempfile

import numpy as np
import pytest

os.environ["DATALENS_DATA_DIR"] = tempfile.mkdtemp(prefix="datalens-test-")
os.environ["GEMINI_API_KEY"] = "test-key"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import google.generativeai as genai  # noqa: E402

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SAMPLE_CSV = os.path.join(REPO_ROOT, "retail_sales.csv")


def fake_vector(text: str, dim: int = 64) -> list[float]:
    """Bag-of-words hashing: texts that share words get similar vectors, like a real embedding."""
    vec = np.zeros(dim)
    for word in str(text).lower().replace("|", " ").replace(":", " ").split():
        vec[int(hashlib.md5(word.encode()).hexdigest(), 16) % dim] += 1.0
    return vec.tolist()


class FakeGemini:
    def __init__(self):
        self.sql = "SELECT region, SUM(revenue) AS total_revenue FROM retail_sales GROUP BY region ORDER BY total_revenue DESC"
        self.embed_calls = 0
        self.last_sql_prompt = ""
        self.fail_with = None

    def embed_content(self, model, content, task_type, **kwargs):
        self.embed_calls += 1
        if isinstance(content, list):
            return {"embedding": [fake_vector(t) for t in content]}
        return {"embedding": fake_vector(content)}

    def make_model(self, name):
        fake = self

        class _Resp:
            def __init__(self, text):
                self.text = text

        class _Model:
            def generate_content(self, prompt, **kwargs):
                if fake.fail_with:
                    raise RuntimeError(fake.fail_with)
                if "expert SQL analyst" in prompt:
                    fake.last_sql_prompt = prompt
                    return _Resp(f"```sql\n{fake.sql};\n```")
                if "JSON list of strings" in prompt:
                    return _Resp('["Insight one about revenue.", "Insight two about regions."]')
                return _Resp("The South region leads revenue.")

        return _Model()


@pytest.fixture
def gemini(monkeypatch):
    fake = FakeGemini()
    monkeypatch.setattr(genai, "embed_content", fake.embed_content)
    monkeypatch.setattr(genai, "GenerativeModel", fake.make_model)
    monkeypatch.setattr(genai, "configure", lambda **kw: None)
    return fake


@pytest.fixture
def client(gemini):
    from fastapi.testclient import TestClient
    from main import app
    return TestClient(app)


@pytest.fixture
def uploaded(client):
    with open(SAMPLE_CSV, "rb") as f:
        res = client.post("/api/upload", files={"file": ("retail_sales.csv", f, "text/csv")})
    assert res.status_code == 200, res.text
    return res.json()
