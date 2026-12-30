# CampusConnect

CampusConnect is a React frontend backed by the existing Flask API and Supabase
tables. Student and organizer actions use Supabase Auth sessions and the roles
on the existing `public.users` rows. The frontend does not contain a service
role key, and it does not seed or replace database records.

## Database migration review

The proposed migration is [Backend/migrations/20261230_campus_connect_app.sql](./Backend/migrations/20261230_campus_connect_app.sql).
It adds nullable event detail columns, enables row-level security, adds policies
based on the existing user roles, and defines RPCs for registration capacity
locking, deregistration, event updates, and visible registration counts.

**The migration has not been executed.** Review the complete SQL and approve it
before applying it in the Supabase SQL Editor. It does not create duplicate
tables or update/delete existing rows. The policy model requires existing
Supabase Auth account UUIDs to match `public.users.id`.

## Local development

### Flask API

From `Backend`, create and activate a virtual environment, install dependencies,
and set the existing Supabase project URL and publishable key:

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

Set `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY` in `Backend/.env`, then run:

```powershell
python app.py
```

The API listens on `http://127.0.0.1:5000`. Never place a Supabase secret or
service-role key in the frontend or commit any `.env` file.

### React frontend

From `frontend`, install packages and create the local environment file:

```powershell
npm ci
Copy-Item .env.example .env
```

Set `VITE_SUPABASE_URL` and `VITE_SUPABASE_PUBLISHABLE_KEY` in `frontend/.env`.
Leave `VITE_API_BASE_URL` blank for local development; Vite proxies `/api` to
the Flask server. Start the frontend with:

```powershell
npm run dev
```

Sign in using an existing Supabase Auth account whose UUID has a matching row
in `public.users`. The app does not create accounts. The selected Student or
Organizer mode is checked against the role returned by the Flask API; switching
roles requires signing in with an account that has that role.

## API workflows

| Method | Endpoint | Access |
| --- | --- | --- |
| `GET` | `/api/health` | Public |
| `GET` | `/api/events` | Public upcoming events with registration counts |
| `GET` | `/api/events/<id>` | Public event details |
| `GET` | `/api/me` | Authenticated profile and role |
| `GET` | `/api/me/events` | Organizer's events |
| `POST` | `/api/events` | Organizer creates an event |
| `PATCH` | `/api/events/<id>` | Owning organizer updates an event |
| `DELETE` | `/api/events/<id>` | Owning organizer deletes an event and cascaded registrations |
| `GET` | `/api/me/registrations` | Student's registrations |
| `POST` | `/api/registrations` | Student registers through the capacity-locked RPC |
| `DELETE` | `/api/registrations/<id>` | Student cancels their registration |
| `GET` | `/api/events/<id>/registrations` | Owning organizer views attendee emails |

The frontend refreshes lists and registration counts automatically. Database
RPCs serialize registration, cancellation, and capacity updates on each event
row to prevent overbooking during simultaneous requests.
The existing schema contains attendee email but not student display names, so
the organizer list shows email and account ID. Banner images are stored as
HTTPS URLs; no Supabase Storage bucket or new table is required.

## Tests

Run backend tests from `Backend`:

```powershell
python -m unittest test_app.py
```

Build the frontend from `frontend`:

```powershell
npm run build
```

## Render deployment

The repository root contains a Render Blueprint for both services. Deploy
`render.yaml`, provide the existing Supabase URL and publishable key for the API
and frontend services, then apply the reviewed SQL migration only after
approval. The Blueprint frontend uses
`https://campus-connect-cfwo.onrender.com` for the Flask API.

## Vercel frontend deployment

Import this GitHub repository into Vercel and configure:

| Setting | Value |
| --- | --- |
| Root Directory | `frontend` |
| Framework Preset | Vite |
| Node.js Version | `22.x` (22.12 or newer) |
| Install Command | `npm ci` |
| Build Command | `npm run build` |
| Output Directory | `dist` |

These settings and the SPA fallback are also defined in
[`frontend/vercel.json`](./frontend/vercel.json). Set the following variables
for **Production** and **Preview** deployments:

| Environment variable | Value |
| --- | --- |
| `VITE_API_BASE_URL` | `https://campus-connect-cfwo.onrender.com` |
| `VITE_SUPABASE_URL` | The existing Supabase project URL |
| `VITE_SUPABASE_PUBLISHABLE_KEY` | The existing Supabase publishable key |

Vite embeds variables prefixed with `VITE_` into browser assets. The publishable
key is intended for client use; never set a Supabase secret or service-role key
in Vercel frontend variables. The API URL must remain HTTPS. Flask allows
cross-origin requests with the `Authorization`, `Content-Type`, and `Accept`
headers and the `GET`, `POST`, `PATCH`, and `DELETE` methods; it does not enable
cookie credentials.
