# Campus Connect API

Flask API backed by Supabase. The local demo uses synthetic example data; Render uses the configured Supabase database.

## Local development

From `Backend`, create and activate a virtual environment, install dependencies, and create `.env` from `.env.example`:

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Set `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY` in `.env`, then run:

```powershell
python app.py
```

For the local sample event response, set `CAMPUS_CONNECT_DEMO_EVENTS=true`. Demo event IDs are not stored in Supabase, so registration requests for them will not succeed. Debug mode is off by default; set `FLASK_DEBUG=true` only for local development.

Run the backend tests with:

```powershell
python -m unittest test_app.py
```

## API

| Method | Endpoint | Access |
| --- | --- | --- |
| `GET` | `/api/health` | Public health check |
| `GET` | `/api/events` | Public event fields |
| `GET` | `/api/events/<id>` | Public event fields |
| `POST` | `/api/registrations` | Supabase Bearer token required |
| `GET` | `/api/me/registrations` | Supabase Bearer token required; returns only the caller's registrations |
| `GET` | `/api/events/<id>/registrations` | Supabase Bearer token required; event organizer only |

Protected requests must include `Authorization: Bearer <Supabase access token>`. CORS allows any origin and permits `Authorization` and `Content-Type`; credentialed browser requests are not enabled. Keep Supabase Row Level Security enabled and never put a service-role key in this app.

## Deploy to Render

1. Push the repository root (the directory containing this `README.md` and `render.yaml`) to GitHub.
2. In Render, create a new Blueprint from that GitHub repository and deploy `render.yaml`.
3. Enter `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY` when prompted. These are marked `sync: false` and are not stored in this repository.
4. Confirm the Supabase schema and RLS policies allow public reads only for intended event fields, authenticated users to read their own registrations, and event organizers to read their event attendees. Enforce unique `(user_id, event_id)` registrations and the foreign keys in the database.

The Blueprint installs `requirements-render.txt`, starts the app with Gunicorn, uses Python 3.14.10, checks `/api/health`, and disables demo data and Flask debug mode in production.

Do not upload `.env`, virtual environments, or Supabase service-role credentials to GitHub.
