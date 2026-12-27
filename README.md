# DataLens AI — Intelligent Business Analytics Platform

Upload a CSV or Excel file and DataLens AI cleans it, profiles it, builds a KPI dashboard and lets you ask questions about it in plain English.

**Live:** [datalensplatform.vercel.app](https://datalensplatform.vercel.app) (frontend on Vercel, FastAPI backend on Render)

## How a question is answered

1. **Retrieve.** On upload, rows are turned into text (`column: value | ...`) and embedded with Gemini (`gemini-embedding-001`). Embeddings are saved next to the session's database. At question time the question is embedded too, and the 5 most similar rows are found with **cosine similarity in NumPy** (no external vector database).
2. **Generate.** Gemini gets the table schema, those 5 real rows and the question, and writes one SQLite `SELECT` statement.
3. **Check.** The SQL must be a single `SELECT` / `WITH ... SELECT` statement with no write keywords and no stacked statements.
4. **Run safely.** The query runs on a **read-only** SQLite connection, with a 5-second time limit and a 1,000-row cap, so even a query that slipped past step 3 cannot change data or hang the server.
5. **Explain.** Gemini summarises the result in 1–2 business sentences; 2-column results also get a bar or line chart.

## Features

- **Auto cleaning:** normalises headers, drops empty columns, removes duplicates, parses dates, turns currency text such as `₹1,200` into numbers, fills gaps with medians or `Unknown`. Every step is listed in a cleaning report.
- **Auto dashboard:** KPI cards, bar, line, pie and correlation heatmap (Recharts).
- **AI insights:** Pandas computes statistics first; Gemini turns them into 3–4 plain-English insights.
- **Export:** cleaned dataset as CSV or JSON, charts as PNG.

## Design limits (on purpose)

- Only a fixed random sample of up to 80 rows is embedded (each row counts against the Gemini per-minute embedding limit, so this fits the free tier; raise `MAX_INDEX_ROWS` with a paid key). If Gemini asks the app to slow down, it waits as long as Gemini says; if embedding stops part-way, the rows already embedded are kept. SQL always runs on the **full** table.
- If embedding fails (for example, the Gemini quota is used up), the upload still works and chat falls back to schema-only prompts.
- Sessions and uploaded data are deleted after 24 hours. On Render's free tier the disk is also reset on redeploy; the app then asks the user to upload again.
- No user accounts: a session is identified by a random UUID.
- Gemini quota: on the free tier the generation model allows only a small number of requests per day (each chat question uses 2, each dashboard insights load 1). When the daily quota is used up the API answers at once with a clear 429 message instead of retrying; the dashboard, cleaning and export keep working because they need no AI. Use a paid key or set `GEMINI_MODEL` to a model with a higher limit for real traffic.

## Tech stack

| Layer | Tools |
|---|---|
| Backend | Python 3.11, FastAPI, Pandas, NumPy, SQLite, `google-generativeai` |
| Frontend | React 18, Vite, Tailwind CSS, Recharts, Axios, html2canvas |
| Tests / CI | pytest + FastAPI TestClient (Gemini is faked, no API key needed), GitHub Actions |
| Hosting | Render (API), Vercel (frontend) |

## Run locally

### 1. Backend

```powershell
cd backend
python -m venv venv
.\venv\Scripts\activate        # macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
copy .env.example .env         # then put your GEMINI_API_KEY in .env
uvicorn main:app --reload --port 8000
```

API docs: http://localhost:8000/docs

### 2. Frontend

```powershell
cd frontend
npm install
npm run dev
```

Open http://localhost:5173. Vite forwards `/api` calls to the backend. A sample file, `retail_sales.csv`, is in the repository root.

## Tests

```powershell
cd backend
pip install -r requirements-dev.txt
pytest
```

The suite covers SQL safety rules, the cleaning pipeline, retrieval (including after a restart), the full upload → dashboard → chat → export flow, read-only enforcement, the query time limit, session expiry and CORS. CI runs it, together with the frontend build, on every push and pull request.

## Configuration

All optional except `GEMINI_API_KEY`; see `backend/.env.example`.

| Variable | Default | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | — | Gemini API key |
| `GEMINI_MODEL` | `gemini-3.5-flash` | Model for SQL, summaries and insights |
| `ALLOWED_ORIGINS` | localhost + the Vercel site | Browser origins allowed by CORS |
| `MAX_INDEX_ROWS` | `80` | Rows embedded per upload |
| `SESSION_TTL_HOURS` | `24` | When uploaded data is deleted |
| `QUERY_TIMEOUT_SECONDS` | `5` | Time limit for one SQL query |
| `GEMINI_TIMEOUT_SECONDS` | `30` | Time limit for one Gemini call |
| `DATALENS_DATA_DIR` | `backend/data` | Where databases and embeddings are stored |

Frontend: `VITE_API_URL` points a production build at a different backend.
