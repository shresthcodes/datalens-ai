import time

import pytest

from utils import retry

DAILY_QUOTA_ERROR = (
    '429 You exceeded your current quota. violations { description: "Generate content requests per day '
    'limit exceeded on Free Tier." quota_id: "GenerateRequestsPerDayPerProjectPerModel-FreeTier" } '
    "retry_delay { seconds: 3754 }"
)


def test_daily_quota_fails_fast_without_retrying(monkeypatch):
    calls = []
    monkeypatch.setattr(time, "sleep", lambda s: pytest.fail("should not sleep on a daily quota error"))

    def fn():
        calls.append(1)
        raise RuntimeError(DAILY_QUOTA_ERROR)

    with pytest.raises(retry.QuotaExceededError) as exc:
        retry.call_with_retry(fn, "test")
    assert len(calls) == 1
    assert exc.value.retry_after_seconds == 3754
    assert "about 63 minutes" in str(exc.value)


def test_per_minute_rate_limit_is_retried(monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda s: None)
    attempts = iter([RuntimeError("429 Resource exhausted"), RuntimeError("429 Resource exhausted"), None])

    def fn():
        err = next(attempts)
        if err:
            raise err
        return "ok"

    assert retry.call_with_retry(fn, "test") == "ok"


def test_chat_and_insights_return_friendly_429(client, gemini, uploaded):
    gemini.fail_with = DAILY_QUOTA_ERROR
    sid = uploaded["session_id"]
    chat = client.post("/api/chat", json={"session_id": sid, "question": "top region"})
    assert chat.status_code == 429
    assert chat.json()["detail"].startswith("The AI service has reached its daily usage limit")
    insights = client.get(f"/api/dashboard/insights/{sid}")
    assert insights.status_code == 429
    # dashboard itself needs no AI and keeps working
    assert client.get(f"/api/dashboard/{sid}").status_code == 200


def test_waits_as_long_as_google_asks(monkeypatch):
    waits = []
    monkeypatch.setattr(time, "sleep", waits.append)
    attempts = iter([RuntimeError("429 Quota exceeded for requests per minute. retry_delay { seconds: 17 }"), None])

    def fn():
        err = next(attempts)
        if err:
            raise err
        return "ok"

    assert retry.call_with_retry(fn, "test") == "ok"
    assert waits == [18]


def test_partial_embedding_is_kept(gemini, monkeypatch):
    import pandas as pd
    from services import vector_service

    real = gemini.embed_content
    calls = {"n": 0}

    def flaky(model, content, task_type, **kw):
        calls["n"] += 1
        if calls["n"] > 1:
            raise RuntimeError("500 internal error")
        return real(model, content, task_type)

    monkeypatch.setattr("google.generativeai.embed_content", flaky)
    df = pd.DataFrame({"n": range(80)})
    sid = "33333333-3333-4333-8333-333333333333"
    assert vector_service.index_dataset(sid, df) == 50  # first batch kept
    assert len(vector_service._CACHE[sid]["documents"]) == 50
