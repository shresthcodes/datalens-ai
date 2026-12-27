import logging
import sqlite3

import pandas as pd
from fastapi import APIRouter, HTTPException

from models.chat_models import ChartData, ChatRequest, ChatResponse, ResultTable
from services.gemini_service import generate_sql, summarize_answer
from services.sqlite_service import QUERY_TIMEOUT_SECONDS, execute_query, get_session, quote_identifier
from services.vector_service import query_context
from utils.session import get_db_path
from utils.retry import QuotaExceededError
from utils.validators import validate_sql_query

logger = logging.getLogger("datalens")

router = APIRouter(prefix="/api/chat", tags=["chat"])

MAX_RESULT_ROWS = 1000
MAX_QUESTION_LENGTH = 500
DATE_HINTS = ("date", "time", "month", "year", "timestamp")


def json_safe(value):
    if isinstance(value, float) and (value != value or value in (float("inf"), float("-inf"))):
        return None
    return value


def build_chart(result_df: pd.DataFrame) -> ChartData | None:
    """A mini chart is drawn when the result has exactly 2 columns and 2-20 rows."""
    if len(result_df.columns) != 2 or not (1 < len(result_df) <= 20):
        return None
    cols = list(result_df.columns)
    num_cols = [c for c in cols if pd.api.types.is_numeric_dtype(result_df[c])]
    char_cols = [c for c in cols if c not in num_cols]
    x_axis, y_axis = (char_cols[0], num_cols[0]) if len(num_cols) == 1 else (cols[0], cols[1])
    chart_type = "line" if any(h in str(x_axis).lower() for h in DATE_HINTS) else "bar"
    records = [{k: json_safe(v) for k, v in r.items()} for r in result_df.to_dict(orient="records")]
    return ChartData(type=chart_type, x_axis=str(x_axis), y_axis=str(y_axis), data=records)


# Plain `def`: runs in a worker thread so Gemini calls do not block the event loop.
@router.post("", response_model=ChatResponse)
def process_chat(request: ChatRequest):
    """
    Natural-language question -> retrieve similar rows -> Gemini writes SQL -> safety check ->
    read-only execution on SQLite -> Gemini summarises the result -> optional mini chart.
    """
    question = request.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="Question cannot be empty.")
    if len(question) > MAX_QUESTION_LENGTH:
        raise HTTPException(status_code=400, detail=f"Question is too long (max {MAX_QUESTION_LENGTH} characters).")

    session_info = get_session(request.session_id)
    if not session_info:
        raise HTTPException(status_code=404, detail="Session not found. Please upload a file first.")
    session_id = request.session_id
    table_name = session_info["table_name"]

    try:
        conn = sqlite3.connect(f"file:{get_db_path(session_id)}?mode=ro", uri=True)
        try:
            columns_info = conn.execute(f"PRAGMA table_info({quote_identifier(table_name)})").fetchall()
        finally:
            conn.close()
        schema_str = "\n".join(f"{col[1]}: {col[2]}" for col in columns_info)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch table schema from database: {e}")

    context_rows: list[str] = []
    try:
        context_rows = query_context(session_id, question, n_results=5)
    except Exception as e:  # retrieval is optional; Gemini still gets the schema
        logger.warning("Context retrieval failed for %s: %s", session_id, e)
    rag_context = "\n".join(context_rows) if context_rows else "No matching rows found."

    try:
        sql_query = generate_sql(schema_info=schema_str, rag_context=rag_context,
                                 user_question=question, table_name=table_name)
    except QuotaExceededError as qe:
        raise HTTPException(status_code=429, detail=str(qe))
    except ValueError as ve:
        raise HTTPException(status_code=503, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Gemini failed to generate SQL query: {e}")

    is_valid, safety_error = validate_sql_query(sql_query)
    if not is_valid:
        raise HTTPException(status_code=400, detail=f"Generated query was blocked: {safety_error}")

    try:
        result_df = execute_query(session_id, sql_query, max_rows=MAX_RESULT_ROWS,
                                  timeout_seconds=QUERY_TIMEOUT_SECONDS)
    except TimeoutError as e:
        raise HTTPException(status_code=422, detail=f"{e} Try a more specific question. Generated Query: {sql_query}")
    except Exception as e:
        raise HTTPException(status_code=422, detail=f"SQL syntax or execution error: {e}. Generated Query: {sql_query}")

    try:
        answer = summarize_answer(question, result_df)
    except Exception as e:
        logger.warning("Summarization failed: %s", e)
        answer = "I ran the query successfully but could not write a summary. The results are shown below."

    result_table = None
    if not result_df.empty:
        result_table = ResultTable(
            columns=[str(c) for c in result_df.columns],
            rows=[[json_safe(v) for v in row] for row in result_df.values.tolist()],
        )

    return ChatResponse(
        question=question,
        answer=answer,
        sql_query=sql_query,
        result_table=result_table,
        chart_data=build_chart(result_df),
        context_used=len(context_rows),
    )
