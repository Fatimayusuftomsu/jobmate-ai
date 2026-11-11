# JobMate AI — installable web app + API + WhatsApp webhook adapter

A mobile-first Progressive Web App (PWA) for live job discovery, role review, pursued-job tracking and evidence-constrained application drafts.

## Included

- Responsive phone-friendly web interface
- Installable PWA manifest and service worker
- FastAPI backend and documented JSON endpoints
- OpenAI Responses API + hosted `web_search`
- SQLite job tracker, deduplication and audit log
- Optional WhatsApp Business Cloud API webhook adapter
- Human approval boundary: no application submission and no recruiter/email sending

## Important: not hosted yet

This ZIP is the source code. It becomes a usable public web app after deployment to a hosting provider with HTTPS and environment variables. This workspace cannot publish it to your hosting account or create Meta credentials for you.

## Local run

Python 3.10+ is required.

```bash
python -m venv .venv
# macOS/Linux:
source .venv/bin/activate
# Windows PowerShell:
# .venv\Scripts\Activate.ps1

pip install -r requirements.txt
cp .env.example .env
```

Edit `.env`:
- `OPENAI_API_KEY`: your API key from the OpenAI Platform.
- `OPENAI_MODEL`: default `gpt-6-astra`, change to a model available to your API project if needed.
- `ADMIN_TOKEN`: a long random secret. Do not leave the example value.

Run:

```bash
uvicorn main:app --host 0.0.0.0 --port 8000
```

Visit `http://localhost:8000`.

In the app, open **Settings & WhatsApp**, enter the `ADMIN_TOKEN`, and save. Then use **Find opportunities**.

## Install on Android

For the install prompt and standalone PWA mode, deploy behind HTTPS first. Open the HTTPS URL in Chrome → browser menu → **Install app** or **Add to Home screen**.

## API endpoints

All `/api/*` endpoints require `Authorization: Bearer <ADMIN_TOKEN>`.

- `GET /api/health`
- `GET /api/jobs`
- `POST /api/search` JSON: `{"query":"remote AI evaluation roles accepting Nigeria","domains":["jobs.lever.co"]}`
- `POST /api/jobs/{id}/pursue`
- `POST /api/jobs/{id}/verify`
- `POST /api/jobs/{id}/draft` JSON: `{"kind":"Cover letter","profile_notes":"..." }`
- `GET /api/audit`

Interactive OpenAPI docs: `/docs`.

## WhatsApp connection

This starter includes a webhook adapter, not an already-connected WhatsApp number. To connect:

1. Create/configure a Meta developer app and add the WhatsApp product.
2. Use a WhatsApp Business Platform phone number and obtain a Cloud API access token and Phone Number ID.
3. Deploy this app to a public HTTPS URL.
4. Set `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_VERIFY_TOKEN` and `WHATSAPP_APP_SECRET` in the hosting environment.
5. In Meta webhook settings, configure callback URL `https://YOUR-DOMAIN/webhook/whatsapp`, use the same verify token, and subscribe to `messages`.
6. Test using a permitted test recipient and follow Meta's current opt-in, template and messaging rules.

Supported inbound commands:
- `HELP`
- `JOBS`
- `STATUS`
- `PURSUE <job ID>`

`FIND <keywords>` currently returns a notice directing the user to run the live search in the web app; it is not wired to trigger a web search from WhatsApp yet. This is intentional for a safer first deployment. Pursue via WhatsApp is an explicit user command, and it does not submit an application.

For WhatsApp Cloud API details, see https://developers.facebook.com/docs/whatsapp/cloud-api and https://whatsappbusiness.com/developers/developer-hub/.

## Safety and production hardening

- This starter is a single-user MVP. Before public use, add proper user accounts, HTTPS, secure token storage, rate limiting, database backups, retention controls and deployment secrets.
- The browser session stores the workspace token in `sessionStorage`. Do not use shared/public devices.
- AI fit scores are estimates. Re-open the source and confirm all facts.
- The starter profile is based on user-provided context and is not a documentary CV.
- Do not add automated application submission or email sending without a separate approval flow, verified recipient/action summary, audit records and provider compliance.
- The service worker caches the static app shell only; job data remains server-side.

## OpenAI API docs

- Responses API: https://developers.openai.com/api/docs/guides/text
- Web search: https://developers.openai.com/api/docs/guides/tools-web-search
- Quickstart: https://developers.openai.com/api/docs/quickstart
