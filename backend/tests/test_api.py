import os
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from services import sqlite_service, vector_service
from utils.session import get_db_path


def test_health(client):
    assert client.get("/api/health").json()["status"] == "healthy"


def test_upload_cleans_and_indexes(uploaded):
    assert uploaded["table_name"] == "retail_sales"
    assert uploaded["row_count"] == 150
    assert uploaded["rows_indexed"] == 80  # sample that fits the free-tier limit
    assert len(uploaded["preview"]) == 10
    assert "order_date" in uploaded["cleaning_report"]["date_columns_detected"]


def test_upload_rejects_bad_files(client):
    res = client.post("/api/upload", files={"file": ("notes.txt", b"hello", "text/plain")})
    assert res.status_code == 422
    big = b"a,b\n" + b"1,2\n" * (3 * 1024 * 1024)  # > 10MB
    res = client.post("/api/upload", files={"file": ("big.csv", big, "text/csv")})
    assert res.status_code == 413


def test_upload_still_works_when_embedding_fails(client, gemini, monkeypatch):
    def broken(*a, **kw):
        raise RuntimeError("quota exhausted")
    monkeypatch.setattr("google.generativeai.embed_content", broken)
    res = client.post("/api/upload", files={"file": ("tiny.csv", b"city,sales\nPune,10\nSurat,20\n", "text/csv")})
    assert res.status_code == 200
    assert res.json()["rows_indexed"] == 0
    # chat still answers using the schema only (this used to crash with a NameError)
    gemini.sql = "SELECT city, sales FROM tiny"
    chat = client.post("/api/chat", json={"session_id": res.json()["session_id"], "question": "sales by city"})
    assert chat.status_code == 200, chat.text
    assert chat.json()["context_used"] == 0


def test_dashboard_and_insights(client, uploaded):
    sid = uploaded["session_id"]
    dash = client.get(f"/api/dashboard/{sid}")
    assert dash.status_code == 200
    assert len(dash.json()["kpi_cards"]) > 0
    ins = client.get(f"/api/dashboard/insights/{sid}")
    assert ins.json()["insights"] == ["Insight one about revenue.", "Insight two about regions."]


def test_chat_end_to_end(client, gemini, uploaded):
    res = client.post("/api/chat", json={"session_id": uploaded["session_id"], "question": "Total revenue by region?"})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["sql_query"].startswith("SELECT region")  # markdown fence and ';' stripped
    assert body["context_used"] == 5
    assert body["result_table"]["columns"] == ["region", "total_revenue"]
    assert body["chart_data"]["type"] == "bar"
    assert "region: " in gemini.last_sql_prompt  # retrieved rows were given to Gemini


def test_chat_keeps_context_after_restart(client, gemini, uploaded):
    vector_service._CACHE.clear()  # server restart wipes memory, files stay
    res = client.post("/api/chat", json={"session_id": uploaded["session_id"], "question": "revenue in South"})
    assert res.json()["context_used"] == 5


def test_chat_blocks_dangerous_sql(client, gemini, uploaded):
    gemini.sql = "DELETE FROM retail_sales"
    res = client.post("/api/chat", json={"session_id": uploaded["session_id"], "question": "delete everything"})
    assert res.status_code == 400
    assert sqlite_service.read_table(uploaded["session_id"], "retail_sales").shape[0] == 150


def test_read_only_connection_even_if_validator_is_bypassed(uploaded):
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        sqlite_service.execute_query(uploaded["session_id"], "INSERT INTO retail_sales (region) VALUES ('x')")


def test_runaway_query_is_stopped(uploaded):
    endless = "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c) SELECT COUNT(*) FROM c"
    with pytest.raises(TimeoutError):
        sqlite_service.execute_query(uploaded["session_id"], endless, timeout_seconds=0.5)


def test_result_rows_are_capped(uploaded):
    df = sqlite_service.execute_query(uploaded["session_id"], "SELECT * FROM retail_sales", max_rows=7)
    assert len(df) == 7


@pytest.mark.parametrize("sid", ["does-not-exist", "../../etc/passwd", "00000000-0000-0000-0000-000000000000"])
def test_unknown_sessions_return_404(client, sid):
    assert client.get(f"/api/dashboard/{sid}").status_code == 404
    assert client.get(f"/api/export/{sid}").status_code == 404
    assert client.post("/api/chat", json={"session_id": sid, "question": "hi"}).status_code == 404


def test_chat_validates_question(client, uploaded):
    sid = uploaded["session_id"]
    assert client.post("/api/chat", json={"session_id": sid, "question": "   "}).status_code == 400
    assert client.post("/api/chat", json={"session_id": sid, "question": "x" * 501}).status_code == 400


def test_export_csv_and_json(client, uploaded):
    sid = uploaded["session_id"]
    csv = client.get(f"/api/export/{sid}?format=csv")
    assert csv.status_code == 200 and csv.text.startswith("order_date,")
    assert len(csv.text.strip().splitlines()) == 151
    assert client.get(f"/api/export/{sid}?format=json").json()[0]["region"]
    assert client.get(f"/api/export/{sid}?format=xml").status_code == 422


def test_cors_only_allows_known_origins(client):
    ok = client.get("/api/health", headers={"Origin": "https://datalensplatform.vercel.app"})
    assert ok.headers.get("access-control-allow-origin") == "https://datalensplatform.vercel.app"
    bad = client.get("/api/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in bad.headers


def test_expired_sessions_are_deleted(uploaded):
    sid = uploaded["session_id"]
    old = (datetime.now(timezone.utc) - timedelta(hours=48)).isoformat()
    conn = sqlite3.connect(sqlite_service.SESSIONS_DB_PATH)
    conn.execute("UPDATE sessions SET created_at = ? WHERE session_id = ?", (old, sid))
    conn.commit()
    conn.close()
    assert sqlite_service.cleanup_expired_sessions() >= 1
    assert not os.path.exists(get_db_path(sid))
    assert sqlite_service.get_session(sid) is None
