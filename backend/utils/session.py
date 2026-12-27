import os
import uuid

# Base directories (DATA_DIR can be overridden, e.g. to a mounted volume or a temp dir in tests)
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.getenv("DATALENS_DATA_DIR", os.path.join(BASE_DIR, "data"))
UPLOADS_DIR = os.path.join(DATA_DIR, "uploads")
DATABASES_DIR = os.path.join(DATA_DIR, "databases")
VECTORS_DIR = os.path.join(DATA_DIR, "chroma_db")  # folder name kept for existing deployments

for directory in [UPLOADS_DIR, DATABASES_DIR, VECTORS_DIR]:
    os.makedirs(directory, exist_ok=True)


def generate_session_id() -> str:
    return str(uuid.uuid4())


def is_valid_session_id(session_id: str) -> bool:
    """Only canonical UUIDs are accepted, so a session id can never be used to build a path elsewhere."""
    if not session_id or not isinstance(session_id, str):
        return False
    try:
        return str(uuid.UUID(session_id)) == session_id.lower()
    except ValueError:
        return False


def get_db_path(session_id: str) -> str:
    return os.path.join(DATABASES_DIR, f"{session_id}.db")


def get_vectors_base(session_id: str) -> str:
    """Base path for a session's saved embeddings (<base>.npy) and row texts (<base>.json)."""
    return os.path.join(VECTORS_DIR, session_id)


def get_upload_path(session_id: str, filename: str) -> str:
    safe_filename = os.path.basename(filename)
    return os.path.join(UPLOADS_DIR, f"{session_id}_{safe_filename}")


def session_exists(session_id: str) -> bool:
    return is_valid_session_id(session_id) and os.path.exists(get_db_path(session_id))
