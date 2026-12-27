import logging
import os
import re

from fastapi import APIRouter, File, HTTPException, UploadFile

from models.upload_models import CleaningReport, ColumnInfo, UploadResponse
from services.cleaning_service import clean_data
from services.file_service import read_file_to_df
from services.profiling_service import profile_dataset
from services.sqlite_service import cleanup_expired_sessions, register_session, save_df_to_sqlite
from services.vector_service import index_dataset
from utils.session import generate_session_id, get_db_path, get_upload_path
from utils.validators import MAX_FILE_SIZE, validate_file_extension

logger = logging.getLogger("datalens")

router = APIRouter(prefix="/api/upload", tags=["upload"])


def make_table_name(filename: str) -> str:
    base_name = os.path.splitext(os.path.basename(filename))[0].lower()
    table_name = re.sub(r"[^a-z0-9_]", "", base_name.replace(" ", "_").replace("-", "_"))
    if not table_name or table_name[0].isdigit():
        table_name = f"table_{table_name}"
    return table_name


def json_safe(value):
    if isinstance(value, float) and (value != value or value in (float("inf"), float("-inf"))):
        return None
    return value


# A plain `def` (not async) makes FastAPI run this in a worker thread, so the slow parts
# (Pandas, Gemini embedding calls, retry sleeps) do not block other users' requests.
@router.post("", response_model=UploadResponse)
def upload_file(file: UploadFile = File(...)):
    """
    Validates a CSV/Excel upload, cleans it, stores it in a per-session SQLite database,
    embeds rows for semantic retrieval, and returns a preview with the cleaning report.
    """
    if not validate_file_extension(file.filename):
        raise HTTPException(status_code=422, detail="Only .csv, .xlsx and .xls files are supported.")

    contents = file.file.read(MAX_FILE_SIZE + 1)  # never read more than the limit into memory
    if len(contents) > MAX_FILE_SIZE:
        raise HTTPException(status_code=413, detail="File size exceeds 10MB limit.")

    try:
        removed = cleanup_expired_sessions()
        if removed:
            logger.info("Removed %d expired sessions", removed)
    except Exception as e:  # cleanup must never block an upload
        logger.warning("Session cleanup failed: %s", e)

    session_id = generate_session_id()
    temp_path = get_upload_path(session_id, file.filename)
    with open(temp_path, "wb") as f:
        f.write(contents)

    try:
        try:
            df = read_file_to_df(temp_path)
        except Exception as e:
            raise HTTPException(status_code=400,
                                detail=f"Failed to parse file: {e}. Ensure the layout is a valid table format.")
        if df.empty or len(df.columns) == 0:
            raise HTTPException(status_code=400, detail="Uploaded file contains no data rows or columns.")

        try:
            cleaned_df, cleaning_report = clean_data(df)
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Auto data cleaning failed: {e}")

        table_name = make_table_name(file.filename)
        try:
            save_df_to_sqlite(cleaned_df, session_id, table_name)
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to save dataset in SQLite: {e}")

        # Retrieval is a helper for the chat, not a requirement for the dashboard: if embedding fails
        # (e.g. Gemini quota), the upload still succeeds and chat runs with schema-only context.
        rows_indexed = 0
        try:
            rows_indexed = index_dataset(session_id, cleaned_df)
        except Exception as e:
            logger.warning("Embedding index failed for %s: %s", session_id, e)

        try:
            register_session(
                session_id=session_id,
                filename=file.filename,
                table_name=table_name,
                row_count=len(cleaned_df),
                column_count=len(cleaned_df.columns),
                date_columns=cleaning_report.get("date_columns_detected", []),
            )
        except Exception as e:
            if os.path.exists(get_db_path(session_id)):
                os.remove(get_db_path(session_id))
            raise HTTPException(status_code=500, detail=f"Failed to register session metadata: {e}")
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)

    preview = [{k: json_safe(v) for k, v in row.items()} for row in cleaned_df.head(10).to_dict(orient="records")]
    columns = [ColumnInfo(name=c["name"], dtype=c["dtype"], null_count=c["null_count"],
                          unique_count=c["unique_count"]) for c in profile_dataset(cleaned_df)]

    return UploadResponse(
        session_id=session_id,
        filename=file.filename,
        table_name=table_name,
        row_count=len(cleaned_df),
        column_count=len(cleaned_df.columns),
        columns=columns,
        preview=preview,
        cleaning_report=CleaningReport(**{k: cleaning_report[k] for k in CleaningReport.model_fields}),
        rows_indexed=rows_indexed,
    )
