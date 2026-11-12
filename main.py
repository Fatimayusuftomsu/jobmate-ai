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
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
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

def connect():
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
    d["meets_hard_filters"] = bool(d["nigeria_eligible"] == "Yes" and d["annual_usd"] is not None
                                   and float(d["annual_usd"]) >= 36000 and d["source_url"] and d["application_url"])
    return d

def auth(authorization):
    token = (authorization or "").removeprefix("Bearer ").strip()
    if not ADMIN_TOKEN or ADMIN_TOKEN == "change-this-before-deploying":
        raise HTTPException(503, "Set a strong ADMIN_TOKEN in your environment before using the API.")
    if not hmac.compare_digest(token, ADMIN_TOKEN):
        raise HTTPException(401, "Invalid access token.")

class SearchRequest(BaseModel):
    query: str = Field(min_length=5, max_length=2000)
    domains: list[str] = []

class DraftRequest(BaseModel):
    kind: str = Field(default="Cover letter", max_length=80)
    profile_notes: str = Field(default="", max_length=5000)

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
    return {"ok": True, "service": "JobMate AI", "whatsapp_configured": bool(WA_TOKEN and WA_PHONE_ID)}

@app.get("/api/jobs")
def jobs(authorization: Optional[str] = Header(None)):
    auth(authorization)
    con = connect()
    rows = con.execute("SELECT * FROM jobs ORDER BY created_at DESC").fetchall()
    con.close()
    return [public_job(r) for r in rows]

@app.post("/api/search")

def search(req: SearchRequest, authorization: Optional[str] = Header(None)):
    auth(authorization)

    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise HTTPException(503, "GEMINI_API_KEY is not configured on the server.")

    domains = [d.strip() for d in req.domains if d.strip()]
    domain_note = ", ".join(domains) if domains else "official employer career sites and reputable job boards"

    prompt = f"""
Find current, live remote/international job postings suitable for a candidate based in Nigeria.
Search request: {req.query}
Preferred sources: {domain_note}
Candidate profile (not independently documentary verified): {json.dumps(PROFILE)}

Hard requirements:
- Explicitly accepts applicants based in Nigeria.
- Advertised compensation at least USD 36,000 annualized.
- Paid role, with original source and application URL available.

Return up to 15 postings as a JSON array with fields:
title, company, location, salary, annual_usd, nigeria_eligible,
source_url, application_url, deadline, requirements, fit_summary,
evidence, gaps, fit_score, verification_note.

Never infer salary or Nigeria eligibility. If unknown, mark unverified.
Distinguish profile statements from verified documentary proof.
Never invent qualifications.
Exclude expired, unpaid, commission-only, suspicious or vague postings.
Do not apply, fill forms, contact employers or send messages.
Return JSON only, no markdown.
"""

    try:
        import httpx

        response = httpx.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent",
            headers={
                "x-goog-api-key": api_key,
                "Content-Type": "application/json"
            },
            json={
                "contents": [{
                    "parts": [{"text": prompt}]
                }],
                "tools": [{"google_search": {}}]
            },
            timeout=120
        )

        response.raise_for_status()
        result = response.json()

        candidates = result.get("candidates", [])
        if not candidates:
            raise ValueError("Gemini returned no results.")

        parts = candidates[0].get("content", {}).get("parts", [])
        raw = "".join(
            part.get("text", "") for part in parts if part.get("text")
        ).strip()

        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw)
        data = json.loads(raw)

        if not isinstance(data, list):
            raise ValueError("Expected a JSON array.")

    except Exception as e:
        raise HTTPException(502, f"Gemini search failed: {str(e)[:400]}")

    con = connect()
    added = 0

    for j in data:
        key = normalize(j)
        if not key or not j.get("source_url"):
            continue

        cur = con.execute("""INSERT OR IGNORE INTO jobs
        (canonical,posting_hash,title,company,location,salary,annual_usd,nigeria_eligible,source_url,
         application_url,deadline,requirements,fit_summary,evidence,gaps,fit_score,status,next_action,created_at,updated_at)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (key,digest(j),j.get("title",""),j.get("company",""),j.get("location",""),j.get("salary",""),
         j.get("annual_usd"),j.get("nigeria_eligible","Unverified"),j.get("source_url",""),
         j.get("application_url",""),j.get("deadline",""),json.dumps(j.get("requirements",[])),
         j.get("fit_summary",""),json.dumps(j.get("evidence",[])),json.dumps(j.get("gaps",[])),
         int(j.get("fit_score",0) or 0),"Discovered","Review source and fit",utcnow(),utcnow()))

        added += cur.rowcount

    con.commit()
    rows = con.execute("SELECT * FROM jobs ORDER BY id DESC LIMIT ?", (len(data),)).fetchall()
    con.close()

    return {"found": len(data), "added": added, "jobs": [public_job(r) for r in rows]}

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

    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise HTTPException(503, "GEMINI_API_KEY is not configured.")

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
        import httpx

        response = httpx.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent",
            headers={
                "x-goog-api-key": api_key,
                "Content-Type": "application/json"
            },
            json={
                "contents": [{
                    "parts": [{"text": prompt}]
                }]
            },
            timeout=120
        )

        response.raise_for_status()
        result = response.json()

        candidates = result.get("candidates", [])
        if not candidates:
            raise ValueError("Gemini returned no response.")

        parts = candidates[0].get("content", {}).get("parts", [])
        draft_text = "".join(
            part.get("text", "") for part in parts if part.get("text")
        ).strip()

        if not draft_text:
            raise ValueError("Gemini returned an empty draft.")

    except Exception as e:
        con.close()
        raise HTTPException(502, f"Gemini drafting failed: {str(e)[:400]}")

    cur = con.execute(
        "INSERT INTO drafts(job_id,kind,content,created_at) VALUES(?,?,?,?)",
        (job_id, req.kind, draft_text, utcnow())
    )

    audit(con, job_id, "DRAFT_CREATED",
          f"{req.kind} draft created; not approved or sent.")

    con.commit()
    draft_id = cur.lastrowid
    con.close()

    return {
        "id": draft_id,
        "kind": req.kind,
        "content": draft_text,
        "sent": False
    }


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
