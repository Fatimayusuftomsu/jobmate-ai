# JobMate AI — Aldra Animated Edition

A mobile-first JobMate AI web app with the Aldra-inspired pastel interface, animated chat/mascot elements, FastAPI backend, SQLite job tracker, three AI provider integrations, and an optional WhatsApp Business webhook adapter.

## What's included

- Redesigned responsive frontend with pastel styling and animated chat elements.
- FastAPI backend based on the latest supplied `main.py`.
- Gemini, Groq and OpenAI text-generation integrations.
- Configurable provider order. Default: Gemini primary, Groq fallback, OpenAI additional fallback.
- `/api/ai/status` endpoint to report configured providers and fallback order.
- SQLite job records, duplicate prevention, application draft records and audit log.
- Progressive Web App manifest and service worker. Cache version has been bumped to refresh the new frontend after deployment.
- Optional WhatsApp Business Cloud API webhook adapter.
- Human approval boundary: JobMate does not submit job applications or send application emails.

## Important before deployment

This ZIP contains source code, not live API credentials. Do not upload a real `.env` file or paste API keys into frontend files or GitHub. Add secrets in your hosting provider's environment-variable settings. Keep your existing production database/volume and `ADMIN_TOKEN`; do not delete them.

The backend uses direct HTTPS requests via `httpx`, so separate Gemini, Groq or OpenAI SDK packages are not required.

## AI provider configuration

Set the following environment variables in Render (or your hosting provider):

- `AI_PRIMARY_PROVIDER=gemini`
- `GEMINI_API_KEY` and optionally `GEMINI_MODEL`
- `GROQ_API_KEY`, optionally `GROQ_MODEL` and `GROQ_SEARCH_MODEL`
- `OPENAI_API_KEY` and optionally `OPENAI_MODEL`

In automatic mode, JobMate tries the configured primary provider first, then the other configured providers. The default order is Gemini → Groq → OpenAI. If you want Groq first later, set `AI_PRIMARY_PROVIDER=groq`; for OpenAI first, set it to `openai`. If a provider is explicitly selected in an API request, only that provider is used for that request.

Provider model availability and web-search tool support depend on the provider account and model. If a provider rejects the configured model or search tool, automatic mode can try the next configured provider.

## Deploy on Render

1. Back up the current GitHub repository before replacing files.
2. Replace the project files with the contents of this ZIP, preserving your Render environment variables and persistent disk/database.
3. Ensure the Render build command installs `requirements.txt` (or uses the included Dockerfile).
4. Ensure the start command is `uvicorn main:app --host 0.0.0.0 --port $PORT`.
5. In Render Environment, keep your existing `ADMIN_TOKEN`, WhatsApp variables and database path. Add the Gemini, Groq and OpenAI API keys. Set `AI_PRIMARY_PROVIDER=gemini`.
6. Deploy, then test `/api/health`, `/docs`, and (with the bearer token) `/api/ai/status`.

## API endpoints

All `/api/*` endpoints require `Authorization: Bearer <ADMIN_TOKEN>`.

- `GET /api/health`
- `GET /api/ai/status`
- `GET /api/jobs`
- `POST /api/search` — JSON supports `query`, `domains`, and optional `provider` (`auto`, `gemini`, `groq`, `openai`).
- `POST /api/jobs/{id}/pursue`
- `POST /api/jobs/{id}/verify`
- `POST /api/jobs/{id}/draft` — JSON supports `kind`, `profile_notes`, and optional `provider`.
- `GET /api/audit`

Interactive API documentation: `/docs`.

## WhatsApp connection

The included WhatsApp panel is a styled interface preview. The backend includes a webhook adapter, but it is not a live WhatsApp connection until Meta credentials and webhook configuration are added. Set `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_VERIFY_TOKEN`, and `WHATSAPP_APP_SECRET` in Render, then configure the Meta callback URL as `https://YOUR-DOMAIN/webhook/whatsapp` and subscribe to `messages`. Follow Meta's current opt-in and messaging rules.

Current inbound commands include `HELP`, `JOBS`, `STATUS`, and `PURSUE <job ID>`. `FIND <keywords>` currently directs the user to the web app; it does not launch a live search from WhatsApp.

## Security and operational notes

- This is a single-workspace MVP, not yet a multi-user SaaS.
- Keep API keys server-side in hosting environment variables.
- Keep a strong, private `ADMIN_TOKEN`.
- The browser stores the workspace token in `sessionStorage`; avoid shared devices.
- Keep persistent storage enabled for the SQLite database. Do not delete the database when redeploying.
- AI fit scores and search results are estimates; users must verify original job postings.
- No applications are automatically submitted.
