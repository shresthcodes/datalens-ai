import logging
import os
from datetime import datetime, timezone

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

load_dotenv()

from routers import chat, dashboard, export, upload  # noqa: E402  (env must be loaded first)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

app = FastAPI(
    title="DataLens AI — Intelligent Business Analytics API",
    description="Backend API powering dataset profiling, auto KPI dashboards, and semantic SQL search Q&A.",
    version="1.1.0",
)

# Only the known frontends may call the API from a browser. Set ALLOWED_ORIGINS (comma-separated)
# in the deployment to override. No cookies are used, so credentials stay off.
DEFAULT_ORIGINS = "http://localhost:5173,http://127.0.0.1:5173,https://datalensplatform.vercel.app"
allowed_origins = [o.strip().rstrip("/") for o in os.getenv("ALLOWED_ORIGINS", DEFAULT_ORIGINS).split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)

app.include_router(upload.router)
app.include_router(dashboard.router)
app.include_router(chat.router)
app.include_router(export.router)


@app.get("/api/health", tags=["system"])
def health_check():
    return {
        "status": "healthy",
        "version": app.version,
        "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=int(os.getenv("PORT", 8000)), reload=True)
