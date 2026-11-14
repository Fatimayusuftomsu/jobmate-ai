
""" JobMate AI scheduled job-search worker. Configure as a Render Cron Job. Runs a search against the deployed web service, then sends WhatsApp alerts for newly inserted qualifying listings. """
import os
import sys
import httpx

API_BASE_URL = os.getenv("JOBMATE_API_URL", "").rstrip("/")
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN", "")
WA_TOKEN = os.getenv("WHATSAPP_ACCESS_TOKEN", "")
WA_PHONE_ID = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "")
WA_ALERT_TO = os.getenv("WHATSAPP_ALERT_TO", "").strip()
GRAPH_VERSION = os.getenv("WHATSAPP_GRAPH_VERSION", "v23.0")

SEARCH_QUERY = os.getenv(
    "AUTOMATED_SEARCH_QUERY",
    "Find newly published remote full-time, contract or consulting jobs open to applicants based in Nigeria in AI data annotation, AI evaluation, LLM evaluation, Hausa/African language technology, localization, linguistic QA, speech data operations, AI program operations and AI engineering-adjacent roles. Prefer compensation of at least USD 36,000 annualized. Return only verifiable current postings."
)

def send_whatsapp(message: str):
    if not (WA_TOKEN and WA_PHONE_ID and WA_ALERT_TO):
        print("WhatsApp alert skipped: missing WHATSAPP_ACCESS_TOKEN, WHATSAPP_PHONE_NUMBER_ID or WHATSAPP_ALERT_TO.")
        return
    url = f"https://graph.facebook.com/{GRAPH_VERSION}/{WA_PHONE_ID}/messages"
    payload = {
        "messaging_product": "whatsapp",
        "to": WA_ALERT_TO,
        "type": "text",
        "text": {"preview_url": True, "body": message[:4000]}
    }
    response = httpx.post(
        url,
        headers={"Authorization": f"Bearer {WA_TOKEN}", "Content-Type": "application/json"},
        json=payload,
        timeout=30
    )
    if response.is_error:
        raise RuntimeError(f"WhatsApp API returned HTTP {response.status_code}: {response.text[:500]}")
    print("WhatsApp notification accepted by Meta.")

def main():
    if not API_BASE_URL or not ADMIN_TOKEN:
        raise RuntimeError("Set JOBMATE_API_URL and ADMIN_TOKEN in the Render Cron Job environment.")
    response = httpx.post(
        f"{API_BASE_URL}/api/search",
        headers={"Authorization": f"Bearer {ADMIN_TOKEN}"},
        json={"query": SEARCH_QUERY, "domains": [], "provider": "auto"},
        timeout=240
    )
    if response.is_error:
        raise RuntimeError(f"JobMate search API returned HTTP {response.status_code}: {response.text[:700]}")
    result = response.json()
    new_jobs = result.get("added_jobs", [])
    print(f"Search completed. Found={result.get('found', 0)}; newly saved={len(new_jobs)}; provider={result.get('provider')}.")
    if not new_jobs:
        print("No newly saved jobs; no notification sent.")
        return
    lines = ["ðŸ’— JobMate AI found new job opportunities:", ""]
    for job in new_jobs[:8]:
        lines.append(f"â€¢ {job.get('title', 'Untitled')} â€” {job.get('company', 'Company not listed')}")
        if job.get("salary"):
            lines.append(f" Pay: {job['salary']}")
        if job.get("location"):
            lines.append(f" Location: {job['location']}")
        link = job.get("application_url") or job.get("source_url")
        if link:
            lines.append(f" Apply / details: {link}")
        lines.append("")
    lines.append("Please verify eligibility, compensation and that the vacancy is still open before applying.")
    send_whatsapp("\n".join(lines))

if __name__ == "__main__":
    main()
