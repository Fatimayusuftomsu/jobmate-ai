import os, json, sqlite3, hashlib, re, hmac
from datetime import datetime, timezone
from typing import Optional
import httpx
from fastapi import FastAPI, HTTPException, Header, Request
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from dotenv import load_dotenv

load_dotenv()
APP_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.getenv("DATABASE_PATH", os.path.join(APP_DIR, "jobmate.sqlite3"))
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip() or "gemini-3.8-flash"
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-6.1-sol").strip() or "gpt-6.1-sol"
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
GROQ_MODEL = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile").strip() or "llama-3.3-70b-versatile"
GROQ_SEARCH_MODEL = os.getenv("GROQ_SEARCH_MODEL", "openai/gpt-oss-20b").strip() or "openai/gpt-oss-20b"
AI_PRIMARY_PROVIDER = os.getenv("AI_PRIMARY_PROVIDER", "gemini").strip().lower()
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN", "change-this-before-deploying")
WA_TOKEN = os.getenv("WHATSAPP_ACCESS_TOKEN", "")
WA_PHONE_ID = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "")
WA_VERIFY_TOKEN = os.getenv("WHATSAPP_VERIFY_TOKEN", "")
WA_APP_SECRET = os.getenv("WHATSAPP_APP_SECRET", "")
GRAPH_VERSION = os.getenv("WHATSAPP_GRAPH_VERSION", "v23.0")

app = FastAPI(title="JobMate AI API", version="1.0.0",
              description="Human-approved job discovery and application preparation. No auto-submission.")
app.mount("/static", StaticFiles(directory=os.path.join(APP_DIR, "static")), name="static")

PROFILE = {
    "candidate": "Nigeria-based professional",
    "minimum_annual_usd": 36000,
    "preferred_employment": ["Full-time", "Contract", "Consulting"],
    "areas": [
        "AI data collection, annotation, quality control and human evaluation",
        "African-language speech and text data operations",
        "Hausa-English translation, MTPE, transcription and localization",
        "Linguistic QA, language-team coordination and localization operations",
        "LLM output evaluation, chatbot testing and language AI evaluation",
        "Contributor coordination, project delivery and program operations",
        "Founder and CEO experience at fytlocalization"
    ],
    "education_context": ["B.Tech Microbiology, Abubakar Tafawa Balewa University"],
    "evidence_warning": "These are user-provided profile statements, not independently verified documentary evidence. Ask for CV lines, work samples, certificates or project records before making strong claims.",
    "do_not_claim_without_evidence": [
        "Professional software engineering/backend engineering experience",
        "Unconfirmed degrees, certificates, employers, dates or achievements",
        "Work authorization outside Nigeria",
        "Unconfirmed language fluency or salary history"
    ]
}

def utcnow():
    return datetime.now(timezone.utc).isoformat()

class PostgresConnectionProxy:
    """Small adapter so existing parameterized SQL can keep using '?' placeholders."""
    def __init__(self, connection):
        self._connection = connection
    def execute(self, query, params=()):
        query = query.replace("?", "%s")
        return self._connection.execute(query, params)
    def commit(self):
        return self._connection.commit()
    def close(self):
        return self._connection.close()

def connect():
    """Return a SQLite connection for local development or PostgreSQL in Render."""
    if DATABASE_URL:
        import psycopg
        from psycopg.rows import dict_row
        con = psycopg.connect(DATABASE_URL, row_factory=dict_row)
        con.execute("""CREATE TABLE IF NOT EXISTS jobs(
          id BIGSERIAL PRIMARY KEY, canonical TEXT UNIQUE, posting_hash TEXT,
          title TEXT, company TEXT, location TEXT, salary TEXT, annual_usd DOUBLE PRECISION,
          nigeria_eligible TEXT, source_url TEXT, application_url TEXT, deadline TEXT,
          requirements TEXT, fit_summary TEXT, evidence TEXT, gaps TEXT, fit_score INTEGER,
          status TEXT DEFAULT 'Discovered', next_action TEXT, created_at TEXT, updated_at TEXT
        )""")
        con.execute("""CREATE TABLE IF NOT EXISTS drafts(
          id BIGSERIAL PRIMARY KEY, job_id BIGINT REFERENCES jobs(id), kind TEXT, content TEXT,
          created_at TEXT
        )""")
        con.execute("""CREATE TABLE IF NOT EXISTS audit(
          id BIGSERIAL PRIMARY KEY, job_id BIGINT, event TEXT, details TEXT,
          actor TEXT, created_at TEXT
        )""")
        con.commit()
        return PostgresConnectionProxy(con)

    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("""CREATE TABLE IF NOT EXISTS jobs(
      id INTEGER PRIMARY KEY AUTOINCREMENT, canonical TEXT UNIQUE, posting_hash TEXT,
      title TEXT, company TEXT, location TEXT, salary TEXT, annual_usd REAL,
      nigeria_eligible TEXT, source_url TEXT, application_url TEXT, deadline TEXT,
      requirements TEXT, fit_summary TEXT, evidence TEXT, gaps TEXT, fit_score INTEGER,
      status TEXT DEFAULT 'Discovered', next_action TEXT, created_at TEXT, updated_at TEXT
    )""")
    con.execute("""CREATE TABLE IF NOT EXISTS drafts(
      id INTEGER PRIMARY KEY AUTOINCREMENT, job_id INTEGER, kind TEXT, content TEXT,
      created_at TEXT, FOREIGN KEY(job_id) REFERENCES jobs(id)
    )""")
    con.execute("""CREATE TABLE IF NOT EXISTS audit(
      id INTEGER PRIMARY KEY AUTOINCREMENT, job_id INTEGER, event TEXT, details TEXT,
      actor TEXT, created_at TEXT
    )""")
    con.commit()
    return con

def audit(con, job_id, event, details, actor="user"):
    con.execute("INSERT INTO audit(job_id,event,details,actor,created_at) VALUES(?,?,?,?,?)",
                (job_id,event,details,actor,utcnow()))
    con.commit()

def normalize(j):
    return re.sub(r"[^a-z0-9]+", " ", f"{j.get('company','')} {j.get('title','')}".lower()).strip()

def digest(j):
    s = "|".join(str(j.get(k,"")) for k in ("company","title","location","source_url","application_url"))
    return hashlib.sha256(s.encode()).hexdigest()

def public_job(r):
    d = dict(r)
    for k in ("requirements","evidence","gaps"):
        try: d[k] = json.loads(d[k] or "[]")
        except Exception: d[k] = []
    annual = safe_number(d.get("annual_usd"), None)
    d["annual_usd"] = annual
    d["meets_hard_filters"] = bool(
        d["nigeria_eligible"] == "Yes"
        and annual is not None
        and annual >= 36000
        and d.get("source_url")
        and d.get("application_url")
    )
    return d

def auth(authorization):
    token = (authorization or "").removeprefix("Bearer ").strip()
    if not ADMIN_TOKEN or ADMIN_TOKEN == "change-this-before-deploying":
        raise HTTPException(503, "Set a strong ADMIN_TOKEN in your environment before using the API.")
    if not hmac.compare_digest(token, ADMIN_TOKEN):
        raise HTTPException(401, "Invalid access token.")

class SearchRequest(BaseModel):
    query: str = Field(min_length=5, max_length=2000)
    domains: list[str] = Field(default_factory=list)
    provider: str = Field(default="auto", pattern="^(auto|gemini|groq|openai)$")

class DraftRequest(BaseModel):
    kind: str = Field(default="Cover letter", max_length=80)
    profile_notes: str = Field(default="", max_length=5000)
    provider: str = Field(default="auto", pattern="^(auto|gemini|groq|openai)$")

@app.get("/")
def home():
    return FileResponse(os.path.join(APP_DIR, "static", "index.html"))

@app.get("/manifest.webmanifest")
def manifest():
    return FileResponse(os.path.join(APP_DIR, "static", "manifest.webmanifest"), media_type="application/manifest+json")

@app.get("/sw.js")
def service_worker():
    return FileResponse(os.path.join(APP_DIR, "static", "sw.js"), media_type="application/javascript")


@app.get("/api/health")
def health():
    database_connected = False
    database_backend = "postgresql" if DATABASE_URL else "sqlite"

    try:
        con = connect()
        con.execute("SELECT 1").fetchone()
        con.close()
        database_connected = True
    except Exception:
        database_connected = False

    return {
        "ok": True,
        "service": "JobMate AI",
        "whatsapp_configured": bool(WA_TOKEN and WA_PHONE_ID),
        "database_backend": database_backend,
        "database_connected": database_connected
    }
  
@app.get("/api/ai/status")
def ai_status(authorization: Optional[str] = Header(None)):
    auth(authorization)
    primary = AI_PRIMARY_PROVIDER if AI_PRIMARY_PROVIDER in ("gemini", "groq", "openai") else "gemini"
    chain = [primary] + [p for p in ("gemini", "groq", "openai") if p != primary]
    return {
        "primary_provider": primary,
        "fallback_order": chain,
        "gemini_configured": bool(os.getenv("GEMINI_API_KEY", "").strip()),
        "groq_configured": bool(os.getenv("GROQ_API_KEY", "").strip()),
        "openai_configured": bool(os.getenv("OPENAI_API_KEY", "").strip()),
        "gemini_model": os.getenv("GEMINI_MODEL", MODEL),
        "groq_model": os.getenv("GROQ_MODEL", GROQ_MODEL),
        "groq_search_model": os.getenv("GROQ_SEARCH_MODEL", GROQ_SEARCH_MODEL),
        "openai_model": os.getenv("OPENAI_MODEL", OPENAI_MODEL)
    }


@app.get("/api/jobs")
def jobs(authorization: Optional[str] = Header(None)):
    auth(authorization)
    con = connect()
    rows = con.execute("SELECT * FROM jobs ORDER BY created_at DESC").fetchall()
    con.close()
    return [public_job(r) for r in rows]


class AIProviderError(Exception):
    """A safe, user-displayable upstream provider error."""
    pass


def gemini_generate(prompt: str, use_search: bool = False) -> str:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    model = os.getenv("GEMINI_MODEL", MODEL).strip() or MODEL
    if not api_key:
        raise AIProviderError("Gemini is not configured: GEMINI_API_KEY is missing.")

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = {"contents": [{"parts": [{"text": prompt}]}]}
    if use_search:
        payload["tools"] = [{"google_search": {}}]

    try:
        response = httpx.post(
            url,
            headers={
                "x-goog-api-key": api_key,
                "Content-Type": "application/json"
            },
            json=payload,
            timeout=120
        )
    except httpx.TimeoutException:
        raise AIProviderError("Gemini request timed out.")
    except httpx.RequestError as exc:
        raise AIProviderError(f"Gemini connection failed: {str(exc)[:180]}")

    if response.is_error:
        try:
            detail = response.json().get("error", {}).get("message", "No error details.")
        except Exception:
            detail = "No error details."
        raise AIProviderError(f"Gemini HTTP {response.status_code}: {detail[:250]}")

    try:
        result = response.json()
    except ValueError:
        raise AIProviderError("Gemini returned invalid JSON.")

    candidates = result.get("candidates") or []
    if not candidates:
        reason = result.get("promptFeedback", {}).get("blockReason", "No candidate returned.")
        raise AIProviderError(f"Gemini returned no candidate: {reason}")

    parts = candidates[0].get("content", {}).get("parts", [])
    output = "".join(
        part.get("text", "") for part in parts
        if isinstance(part, dict) and part.get("text")
    ).strip()

    if not output:
        finish_reason = candidates[0].get("finishReason", "unknown")
        raise AIProviderError(f"Gemini returned no text. Finish reason: {finish_reason}")
    return output


def groq_generate(prompt: str, use_search: bool = False) -> str:
    """Generate text with Groq. Browser search uses a Groq model that supports it."""
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key:
        raise AIProviderError("Groq is not configured: GROQ_API_KEY is missing.")

    model = (
        os.getenv("GROQ_SEARCH_MODEL", GROQ_SEARCH_MODEL).strip()
        if use_search
        else os.getenv("GROQ_MODEL", GROQ_MODEL).strip()
    )
    payload = {
        "model": model or (GROQ_SEARCH_MODEL if use_search else GROQ_MODEL),
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.2,
        "max_completion_tokens": 6000
    }
    if use_search:
        payload["tools"] = [{"type": "browser_search"}]
        payload["tool_choice"] = "required"

    try:
        response = httpx.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json=payload,
            timeout=120
        )
    except httpx.TimeoutException:
        raise AIProviderError("Groq request timed out.")
    except httpx.RequestError as exc:
        raise AIProviderError(f"Groq connection failed: {str(exc)[:180]}")

    if response.is_error:
        try:
            detail = response.json().get("error", {}).get("message", "No error details.")
        except Exception:
            detail = "No error details."
        raise AIProviderError(f"Groq HTTP {response.status_code}: {detail[:250]}")

    try:
        result = response.json()
        output = result["choices"][0]["message"].get("content") or ""
    except (ValueError, KeyError, IndexError, TypeError):
        raise AIProviderError("Groq returned an invalid response.")

    if not isinstance(output, str) or not output.strip():
        raise AIProviderError("Groq returned no text output.")
    return output.strip()


def _openai_response_text(result: dict) -> str:
    """Extract text from the OpenAI Responses API output."""
    direct_text = result.get("output_text")
    if isinstance(direct_text, str) and direct_text.strip():
        return direct_text.strip()

    chunks = []
    for item in result.get("output", []):
        if not isinstance(item, dict):
            continue
        if item.get("type") == "message":
            for content in item.get("content", []):
                if isinstance(content, dict) and content.get("type") == "output_text":
                    text_value = content.get("text", "")
                    if text_value:
                        chunks.append(text_value)
    return "\n".join(chunks).strip()


def openai_generate(prompt: str, use_search: bool = False) -> str:
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    model = os.getenv("OPENAI_MODEL", OPENAI_MODEL).strip() or OPENAI_MODEL
    if not api_key:
        raise AIProviderError("OpenAI fallback is not configured: OPENAI_API_KEY is missing.")

    payload = {
        "model": model,
        "input": prompt
    }
    if use_search:
        payload["tools"] = [{"type": "web_search"}]

    try:
        response = httpx.post(
            "https://api.openai.com/v1/responses",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json"
            },
            json=payload,
            timeout=120
        )
    except httpx.TimeoutException:
        raise AIProviderError("OpenAI request timed out.")
    except httpx.RequestError as exc:
        raise AIProviderError(f"OpenAI connection failed: {str(exc)[:180]}")

    if response.is_error:
        try:
            detail = response.json().get("error", {}).get("message", "No error details.")
        except Exception:
            detail = "No error details."
        raise AIProviderError(f"OpenAI HTTP {response.status_code}: {detail[:250]}")

    try:
        result = response.json()
    except ValueError:
        raise AIProviderError("OpenAI returned invalid JSON.")

    output = _openai_response_text(result)
    if not output:
        raise AIProviderError("OpenAI returned no text output.")
    return output


def generate_ai_text(
    prompt: str,
    use_search: bool = False,
    requested_provider: str = "auto"
):
    """Auto mode: configured primary first, then the other providers as fallbacks."""
    selected = (requested_provider or "auto").strip().lower()
    allowed = ("auto", "gemini", "groq", "openai")
    if selected not in allowed:
        raise HTTPException(400, "provider must be auto, gemini, groq or openai.")

    if selected == "auto":
        primary = AI_PRIMARY_PROVIDER if AI_PRIMARY_PROVIDER in ("gemini", "groq", "openai") else "gemini"
        providers = [primary] + [p for p in ("gemini", "groq", "openai") if p != primary]
    else:
        providers = [selected]

    errors = []
    for provider in providers:
        try:
            if provider == "gemini":
                return gemini_generate(prompt, use_search), "gemini"
            if provider == "groq":
                return groq_generate(prompt, use_search), "groq"
            if provider == "openai":
                return openai_generate(prompt, use_search), "openai"
        except AIProviderError as exc:
            errors.append(f"{provider}: {str(exc)}")

    raise HTTPException(502, "All AI providers failed. " + " | ".join(errors))



def parse_json_array(raw: str) -> list:
    """Parse a JSON array even if Gemini wraps it in a Markdown code fence or extra text."""
    cleaned = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", raw.strip(), flags=re.IGNORECASE)
    start = cleaned.find("[")
    if start < 0:
        raise ValueError("The AI provider did not return a JSON array.")
    parsed, _ = json.JSONDecoder().raw_decode(cleaned[start:])
    if not isinstance(parsed, list):
        raise ValueError("Expected the AI provider to return a JSON array.")
    if not all(isinstance(item, dict) for item in parsed):
        raise ValueError("The AI provider returned a job entry that was not a JSON object.")
    return parsed


def safe_json_list(value):
    """Keep database JSON columns predictable."""
    if isinstance(value, list):
        return value
    if value is None:
        return []
    return [value]


def safe_number(value, default=0):
    try:
        if value is None or isinstance(value, bool):
            return default
        number = float(value)
        if number != number or number in (float("inf"), float("-inf")):
            return default
        return number
    except (TypeError, ValueError):
        return default


@app.post("/api/search")
def search(req: SearchRequest, authorization: Optional[str] = Header(None)):
    auth(authorization)

    domains = [d.strip() for d in req.domains if d.strip()]
    domain_note = ", ".join(domains) if domains else "official employer career sites and reputable job boards"

    prompt = f"""
Find current, live remote/international job postings suitable for a candidate based in Nigeria.
Search request: {req.query}
Preferred sources: {domain_note}
Candidate profile (not independently documentary verified): {json.dumps(PROFILE)}

Hard requirements:
- Explicitly accepts applicants based in Nigeria. Do not assume remote means worldwide.
- Advertised compensation is at least USD 36,000 annualized. Do not infer or estimate missing pay.
- Paid role, with original source URL and application URL available.
- Prefer full-time, contract or consulting roles.
- Search for relevant language, Hausa, AI data, LLM evaluation, localization, linguistic QA,
  speech data, annotation and program/operations roles.
- Return only real postings that can be traced to the original employer or a reputable source.
- Do not invent job titles, companies, salaries, URLs, deadlines or eligibility.

Return a JSON array only. Each array item must be an object with these fields:
title, company, location, salary, annual_usd, nigeria_eligible,
source_url, application_url, deadline, requirements, fit_summary,
evidence, gaps, fit_score, verification_note.

For nigeria_eligible use exactly "Yes", "No", or "Unverified".
For unknown annual_usd use null. requirements, evidence and gaps must be arrays.
fit_score must be an integer from 0 to 100.
Never infer salary or Nigeria eligibility. If unknown, mark unverified.
Distinguish profile statements from verified documentary proof.
Never invent qualifications.
Exclude expired, unpaid, commission-only, suspicious or vague postings.
Do not apply, fill forms, contact employers or send messages.
If no qualifying roles are found, return [].
Return valid JSON only, without Markdown fences or explanatory text.
"""

    try:
        raw, provider_used = generate_ai_text(
            prompt, use_search=True, requested_provider=req.provider
        )
        data = parse_json_array(raw)
    except HTTPException:
        raise
    except (ValueError, json.JSONDecodeError) as e:
        raise HTTPException(502, f"AI search response could not be parsed: {str(e)[:250]}")
    except Exception as e:
        raise HTTPException(502, f"AI search failed: {str(e)[:250]}")

    con = connect()
    added = 0
    valid_count = 0
    added_jobs = []

    try:
        for j in data:
            title = str(j.get("title") or "").strip()
            company = str(j.get("company") or "").strip()
            source_url = str(j.get("source_url") or "").strip()
            if not title or not company or not source_url.startswith(("https://", "http://")):
                continue

            valid_count += 1
            key = normalize({"company": company, "title": title})
            if not key:
                continue

            annual_usd = j.get("annual_usd")
            annual_usd = safe_number(annual_usd, None) if annual_usd is not None else None
            if annual_usd is not None and annual_usd <= 0:
                annual_usd = None

            fit_score = int(max(0, min(100, safe_number(j.get("fit_score"), 0))))
            nigeria_eligible = str(j.get("nigeria_eligible") or "Unverified").strip()
            if nigeria_eligible not in ("Yes", "No", "Unverified"):
                nigeria_eligible = "Unverified"

            insert_sql = """INSERT INTO jobs
            (canonical,posting_hash,title,company,location,salary,annual_usd,nigeria_eligible,source_url,
             application_url,deadline,requirements,fit_summary,evidence,gaps,fit_score,status,next_action,created_at,updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"""
            if DATABASE_URL:
                insert_sql += " ON CONFLICT (canonical) DO NOTHING"
            else:
                insert_sql = insert_sql.replace("INSERT INTO jobs", "INSERT OR IGNORE INTO jobs", 1)
            params = (key, digest({
                "company": company, "title": title,
                "location": j.get("location", ""),
                "source_url": source_url,
                "application_url": j.get("application_url", "")
            }), title, company, str(j.get("location") or ""), str(j.get("salary") or ""),
                annual_usd, nigeria_eligible, source_url,
                str(j.get("application_url") or ""), str(j.get("deadline") or ""),
                json.dumps(safe_json_list(j.get("requirements"))),
                str(j.get("fit_summary") or ""),
                json.dumps(safe_json_list(j.get("evidence"))),
                json.dumps(safe_json_list(j.get("gaps"))),
                fit_score, "Discovered", "Review source and fit", utcnow(), utcnow())
            cur = con.execute(insert_sql, params)

            if cur.rowcount > 0:
                added += 1
                if DATABASE_URL:
                    saved = con.execute("SELECT id FROM jobs WHERE canonical=?", (key,)).fetchone()
                    saved_id = saved["id"] if saved else None
                else:
                    saved_id = cur.lastrowid
                added_jobs.append({
                    "id": saved_id,
                    "title": title,
                    "company": company,
                    "salary": str(j.get("salary") or ""),
                    "location": str(j.get("location") or ""),
                    "application_url": str(j.get("application_url") or ""),
                    "source_url": source_url
                })

        con.commit()
        rows = con.execute(
            "SELECT * FROM jobs ORDER BY id DESC LIMIT ?",
            (max(valid_count, 1),)
        ).fetchall()
        return {
            "found": valid_count,
            "added": added,
            "added_jobs": added_jobs,
            "provider": provider_used,
            "jobs": [public_job(r) for r in rows]
        }
    finally:
        con.close()


@app.post("/api/jobs/{job_id}/pursue")
def pursue(job_id: int, authorization: Optional[str] = Header(None)):
    auth(authorization); con = connect()
    row = con.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    if not row: con.close(); raise HTTPException(404,"Job not found")
    con.execute("UPDATE jobs SET status='Pursued',next_action='Re-open and verify original posting',updated_at=? WHERE id=?", (utcnow(),job_id))
    audit(con,job_id,"PURSUED","User explicitly chose to pursue this role.")
    con.close()
    return {"ok":True,"status":"Pursued"}

@app.post("/api/jobs/{job_id}/verify")
def verify(job_id: int, authorization: Optional[str] = Header(None)):
    auth(authorization); con=connect()
    row=con.execute("SELECT * FROM jobs WHERE id=?",(job_id,)).fetchone()
    if not row: con.close(); raise HTTPException(404,"Job not found")
    con.execute("UPDATE jobs SET status='Verified',next_action='Review evidence and prepare drafts',updated_at=? WHERE id=?",(utcnow(),job_id))
    audit(con,job_id,"SOURCE_VERIFIED","User attested that employer, role, location, Nigeria eligibility, compensation, deadline and application route were checked.")
    con.close()
    return {"ok":True,"status":"Verified","note":"This records your verification attestation; the application is still not submitted."}

@app.post("/api/jobs/{job_id}/draft")
def draft(job_id: int, req: DraftRequest, authorization: Optional[str] = Header(None)):
    auth(authorization)

    con = connect()
    row = con.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()

    if not row:
        con.close()
        raise HTTPException(404, "Job not found")

    job = public_job(row)
    prompt = f"""Draft a {req.kind} for this role. Use only candidate profile facts below.
Candidate profile: {json.dumps(PROFILE)}
User-added evidence/notes: {req.profile_notes}
Job: {json.dumps(job)}

Do not invent qualifications, employers, dates, metrics, certificates, language fluency or salary history.
Use [CONFIRM: ...] placeholders for unsupported facts.
Distinguish user-provided claims from documentary evidence.
Do not say the candidate has applied.
Do not send anything.
Provide the draft, then a short factual-checklist."""

    try:
        draft_text, provider_used = generate_ai_text(
            prompt, use_search=False, requested_provider=req.provider
        )
        cur = con.execute(
            "INSERT INTO drafts(job_id,kind,content,created_at) VALUES(?,?,?,?) RETURNING id",
            (job_id, req.kind, draft_text, utcnow())
        )
        audit(con, job_id, "DRAFT_CREATED",
              f"{req.kind} draft created; not approved or sent.")
        con.commit()
        draft_row = cur.fetchone()
        draft_id = draft_row["id"] if DATABASE_URL else draft_row[0]
        return {
            "id": draft_id,
            "kind": req.kind,
            "content": draft_text,
            "provider": provider_used,
            "sent": False
        }
    finally:
        con.close()


@app.get("/api/audit")
def audit_log(authorization: Optional[str] = Header(None)):
    auth(authorization); con=connect()
    rows=con.execute("SELECT * FROM audit ORDER BY id DESC LIMIT 250").fetchall()
    con.close(); return [dict(r) for r in rows]

@app.get("/webhook/whatsapp")
async def whatsapp_verify(request: Request):
    q=request.query_params
    if q.get("hub.mode")=="subscribe" and q.get("hub.verify_token")==WA_VERIFY_TOKEN and WA_VERIFY_TOKEN:
        return PlainTextResponse(q.get("hub.challenge",""))
    raise HTTPException(403,"Webhook verification failed")

async def wa_send(to, body):
    if not (WA_TOKEN and WA_PHONE_ID):
        return
    url=f"https://graph.facebook.com/{GRAPH_VERSION}/{WA_PHONE_ID}/messages"
    headers={"Authorization":f"Bearer {WA_TOKEN}","Content-Type":"application/json"}
    payload={"messaging_product":"whatsapp","to":to,"type":"text","text":{"body":body}}
    async with httpx.AsyncClient(timeout=15) as client:
        await client.post(url,headers=headers,json=payload)

@app.post("/webhook/whatsapp")
async def whatsapp_inbound(request: Request):
    body=await request.body()
    if WA_APP_SECRET:
        signature=request.headers.get("X-Hub-Signature-256","")
        expected="sha256="+hmac.new(WA_APP_SECRET.encode(),body,"sha256").hexdigest()
        if not hmac.compare_digest(signature,expected):
            raise HTTPException(403,"Invalid webhook signature")
    try: data=json.loads(body)
    except Exception: return {"ok":True}
    for entry in data.get("entry",[]):
        for change in entry.get("changes",[]):
            value=change.get("value",{})
            for msg in value.get("messages",[]):
                sender=msg.get("from","")
                text=(msg.get("text",{}).get("body","") or "").strip()
                upper=text.upper()
                if not sender or not text: continue
                if upper in ("HI","HELLO","START","HELP"):
                    reply=("Welcome to JobMate AI. Commands:\n"
                           "FIND <keywords> — discover roles\n"
                           "JOBS — list recent opportunities\n"
                           "STATUS — show tracked counts\n"
                           "PURSUE <job ID> — add a role to your pursued list\n"
                           "Important: WhatsApp pursuit does not submit applications. Drafting and final submission remain under your control.")
                elif upper.startswith("FIND "):
                    reply=("I received your search request. Use the JobMate web app to run a live search and review source links. "
                           "WhatsApp search execution is not enabled in this starter release.")
                elif upper=="JOBS":
                    con=connect(); rows=con.execute("SELECT id,title,company,status FROM jobs ORDER BY id DESC LIMIT 8").fetchall(); con.close()
                    reply="Recent jobs:\n"+"\n".join([f"#{r['id']} {r['title']} — {r['company']} ({r['status']})" for r in rows]) if rows else "No jobs saved yet. Open the JobMate web app to search."
                elif upper=="STATUS":
                    con=connect()
                    total=con.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
                    pursued=con.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('Pursued','Verified')").fetchone()[0]
                    con.close(); reply=f"Saved opportunities: {total}\nPursued/verified: {pursued}\nNo applications have been submitted by JobMate."
                elif upper.startswith("PURSUE "):
                    try:
                        jid=int(text.split()[1]); con=connect()
                        row=con.execute("SELECT id,title,company FROM jobs WHERE id=?",(jid,)).fetchone()
                        if row:
                            con.execute("UPDATE jobs SET status='Pursued',next_action='Verify original source',updated_at=? WHERE id=?",(utcnow(),jid))
                            audit(con,jid,"PURSUED","Pursuit explicitly requested via WhatsApp.",actor="whatsapp")
                            reply=f"Added #{jid} {row['title']} at {row['company']} to your pursued list. This is not an application submission."
                        else: reply="I couldn't find that job ID."
                        con.close()
                    except Exception: reply="Use PURSUE followed by a valid job ID, e.g. PURSUE 12."
                else:
                    reply="I didn't recognise that command. Send HELP to see available commands."
                await wa_send(sender,reply)
    return {"ok":True}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=int(os.getenv("PORT","8000")))
