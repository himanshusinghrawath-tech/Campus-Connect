import os
from datetime import datetime
from urllib.parse import urlparse
from uuid import UUID

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request
from postgrest import APIError
from supabase import Client, create_client
from supabase_auth.errors import AuthApiError, AuthError

load_dotenv()

supabase_url = os.environ.get("SUPABASE_URL")
supabase_key = os.environ.get("SUPABASE_PUBLISHABLE_KEY")
if not supabase_url or not supabase_key:
    raise RuntimeError(
        "SUPABASE_URL and SUPABASE_PUBLISHABLE_KEY must be configured"
    )

app = Flask(__name__)
supabase: Client = create_client(supabase_url, supabase_key)
app.config["USE_LOCAL_DEMO_EVENTS"] = (
    os.environ.get("CAMPUS_CONNECT_DEMO_EVENTS", "false").strip().lower()
    in {"1", "true", "yes"}
)

DEMO_USERS = [
    {"email": f"demo.{name}@example.com"}
    for name in ("organizer", "host", "asha", "rahul", "priya")
] + [
    {"email": f"demo.user{number:03d}@example.com"}
    for number in range(6, 36)
]
DEMO_EVENTS = [
    {
        "capacity": 50,
        "id": "70000000-0000-4000-8000-000000000001",
        "organizer_id": "80000000-0000-4000-8000-000000000001",
        "status": "upcoming",
        "title": "Python Workshop",
    },
    {
        "capacity": 100,
        "id": "70000000-0000-4000-8000-000000000002",
        "organizer_id": "80000000-0000-4000-8000-000000000001",
        "status": "upcoming",
        "title": "AI Workshop",
    },
    {
        "capacity": 40,
        "id": "70000000-0000-4000-8000-000000000003",
        "organizer_id": "80000000-0000-4000-8000-000000000001",
        "status": "upcoming",
        "title": "Machine Learning",
    },
    {
        "capacity": 80,
        "id": "70000000-0000-4000-8000-000000000004",
        "organizer_id": "80000000-0000-4000-8000-000000000001",
        "status": "upcoming",
        "title": "Data Science",
    },
]
PUBLIC_EVENT_FIELDS = (
    "id,organizer_id,title,capacity,status,description,category,starts_at,"
    "ends_at,venue,registration_deadline,banner_url"
)
EVENT_STATUSES = {"draft", "upcoming", "published", "closed", "completed"}
EVENT_FIELDS = {
    "title",
    "capacity",
    "status",
    "description",
    "category",
    "starts_at",
    "ends_at",
    "venue",
    "registration_deadline",
    "banner_url",
}


@app.after_request
def add_cors_headers(response):
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Headers"] = (
        "Authorization, Content-Type, Accept"
    )
    response.headers["Access-Control-Allow-Methods"] = (
        "GET, POST, PATCH, DELETE, OPTIONS"
    )
    return response


def authenticated_context():
    parts = request.headers.get("Authorization", "").split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        return None, (jsonify({"error": "Bearer token required"}), 401)

    token = parts[1].strip()
    client = create_client(supabase_url, supabase_key)
    try:
        auth_response = client.auth.get_user(token)
    except AuthApiError as error:
        if error.status in (400, 401, 403):
            return None, (jsonify({"error": "Invalid or expired access token"}), 401)
        app.logger.error("Supabase authentication failed: %s", error.message)
        return None, (jsonify({"error": "Authentication service unavailable"}), 503)
    except AuthError as error:
        app.logger.error("Supabase authentication failed: %s", error.message)
        return None, (jsonify({"error": "Authentication service unavailable"}), 503)

    if auth_response is None or auth_response.user is None:
        return None, (jsonify({"error": "Invalid or expired access token"}), 401)

    client.postgrest.auth(token)
    return (auth_response.user, client), None


def database_error(error: APIError):
    app.logger.error("Supabase request failed: %s", error.message)
    return jsonify({"error": "Database request failed"}), 500


def database_action_error(error: APIError):
    message = (error.message or "").lower()
    if error.code == "23505" or "already_registered" in message:
        return jsonify({"error": "User is already registered for this event"}), 409
    if "event_full" in message:
        return jsonify({"error": "Event is at capacity"}), 409
    if "event_closed" in message:
        return jsonify({"error": "Registration is closed for this event"}), 409
    if "capacity_below_registrations" in message:
        return jsonify(
            {"error": "Capacity cannot be lower than current registrations"}
        ), 409
    if "event_not_found" in message:
        return jsonify({"error": "Event not found"}), 404
    if "registration_not_found" in message:
        return jsonify({"error": "Registration not found"}), 404
    if error.code == "42501" or "organizer_role_required" in message:
        return jsonify({"error": "This action is not permitted"}), 403
    if error.code in {"22023", "22P02", "22007"}:
        return jsonify({"error": "Invalid event data"}), 400
    return database_error(error)


def authenticated_profile(required_role=None):
    context, error_response = authenticated_context()
    if error_response:
        return None, error_response
    user, client = context

    try:
        response = (
            client.table("users")
            .select("id,email,role")
            .eq("id", str(user.id))
            .limit(1)
            .execute()
        )
    except APIError as error:
        return None, database_error(error)

    if not response.data:
        return None, (jsonify({"error": "User profile not found"}), 403)

    profile = {
        **response.data[0],
        "role": str(response.data[0].get("role", "")).lower(),
    }
    if profile["role"] not in {"student", "organizer"}:
        return None, (jsonify({"error": "User role is not supported"}), 403)
    if required_role and profile.get("role") != required_role:
        return None, (jsonify({"error": f"{required_role.title()} access required"}), 403)

    return (user, client, profile), None


def with_registration_counts(events, client):
    if not events:
        return events, None

    try:
        response = client.rpc(
            "get_event_registration_counts",
            {"p_event_ids": [event["id"] for event in events]},
        ).execute()
    except APIError as error:
        return None, database_error(error)

    counts = {
        row["event_id"]: row["registration_count"]
        for row in (response.data or [])
    }
    return [
        {**event, "registration_count": counts.get(event["id"], 0)}
        for event in events
    ], None


def normalize_event_payload(payload, *, partial=False):
    if not isinstance(payload, dict):
        return None, "Request body must be a JSON object"

    unknown_fields = set(payload) - EVENT_FIELDS
    if unknown_fields:
        return None, "Unsupported event field"
    if not partial and not payload.get("title"):
        return None, "title is required"
    if not partial and "capacity" not in payload:
        payload = {**payload, "capacity": 50}

    changes = {}
    for field, value in payload.items():
        if field == "title":
            if not isinstance(value, str) or not value.strip() or len(value) > 200:
                return None, "title must contain 1 to 200 characters"
            changes[field] = value.strip()
        elif field == "capacity":
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                return None, "capacity must be a positive integer"
            changes[field] = value
        elif field == "status":
            if not isinstance(value, str) or value not in EVENT_STATUSES:
                return None, (
                    "status must be draft, upcoming, published, closed, or completed"
                )
            changes[field] = value
        elif field in {"starts_at", "ends_at", "registration_deadline"}:
            if value is None or value == "":
                changes[field] = None
                continue
            if not isinstance(value, str):
                return None, f"{field} must be an ISO 8601 datetime"
            try:
                parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                return None, f"{field} must be an ISO 8601 datetime"
            if parsed.tzinfo is None:
                return None, f"{field} must include a timezone"
            changes[field] = value
        elif field == "banner_url":
            if value in (None, ""):
                changes[field] = None
            elif (
                not isinstance(value, str)
                or urlparse(value).scheme != "https"
                or not urlparse(value).netloc
            ):
                return None, "banner_url must be an HTTPS URL"
            else:
                changes[field] = value
        elif field in {"description", "category", "venue"}:
            if value is not None and not isinstance(value, str):
                return None, f"{field} must be text"
            changes[field] = value.strip() if isinstance(value, str) else None

    if "starts_at" in changes and "ends_at" in changes:
        if changes["starts_at"] and changes["ends_at"]:
            start = datetime.fromisoformat(
                changes["starts_at"].replace("Z", "+00:00")
            )
            end = datetime.fromisoformat(changes["ends_at"].replace("Z", "+00:00"))
            if end <= start:
                return None, "ends_at must be later than starts_at"

    if "starts_at" in changes and "registration_deadline" in changes:
        if changes["starts_at"] and changes["registration_deadline"]:
            start = datetime.fromisoformat(
                changes["starts_at"].replace("Z", "+00:00")
            )
            deadline = datetime.fromisoformat(
                changes["registration_deadline"].replace("Z", "+00:00")
            )
            if deadline > start:
                return None, "registration_deadline must be before starts_at"

    if not partial:
        changes.setdefault("status", "upcoming")
    return changes, None


def valid_uuid(value):
    if not isinstance(value, str):
        return False
    try:
        UUID(value)
    except ValueError:
        return False
    return True


@app.get("/")
def index():
    if app.config["USE_LOCAL_DEMO_EVENTS"]:
        return render_template("users.html", users=DEMO_USERS)
    return jsonify({"service": "Campus Connect API"})


@app.get("/api/health")
def health():
    return jsonify({"service": "Campus Connect API"})


@app.get("/api/me")
def get_current_profile():
    context, error_response = authenticated_profile()
    if error_response:
        return error_response
    user, _, profile = context
    return jsonify(
        {
            "id": str(user.id),
            "email": profile.get("email") or user.email,
            "role": profile["role"],
        }
    )


@app.get("/events/<uuid:event_id>")
def event_page(event_id: UUID):
    if app.config["USE_LOCAL_DEMO_EVENTS"]:
        event = next(
            (item for item in DEMO_EVENTS if item["id"] == str(event_id)),
            None,
        )
        if event is None:
            return render_template("event_not_found.html"), 404
        return render_template("event_detail.html", event=event)

    try:
        response = (
            supabase.table("events")
            .select(PUBLIC_EVENT_FIELDS)
            .eq("id", str(event_id))
            .limit(1)
            .execute()
        )
    except APIError as error:
        return database_error(error)

    if not response.data:
        return render_template("event_not_found.html"), 404
    return render_template("event_detail.html", event=response.data[0])


@app.get("/api/events")
def list_events():
    if app.config["USE_LOCAL_DEMO_EVENTS"]:
        return jsonify([{**event, "registration_count": 0} for event in DEMO_EVENTS])

    try:
        response = supabase.table("events").select(PUBLIC_EVENT_FIELDS).execute()
    except APIError as error:
        return database_error(error)

    events, error_response = with_registration_counts(response.data, supabase)
    if error_response:
        return error_response
    return jsonify(events)


@app.get("/api/events/<uuid:event_id>")
def get_event(event_id: UUID):
    if app.config["USE_LOCAL_DEMO_EVENTS"]:
        event = next(
            (item for item in DEMO_EVENTS if item["id"] == str(event_id)),
            None,
        )
        if event is None:
            return jsonify({"error": "Event not found"}), 404
        return jsonify({**event, "registration_count": 0})

    try:
        response = (
            supabase.table("events")
            .select(PUBLIC_EVENT_FIELDS)
            .eq("id", str(event_id))
            .limit(1)
            .execute()
        )
    except APIError as error:
        return database_error(error)

    if not response.data:
        return jsonify({"error": "Event not found"}), 404
    events, error_response = with_registration_counts(response.data, supabase)
    if error_response:
        return error_response
    return jsonify(events[0])


@app.get("/api/me/events")
def list_my_events():
    context, error_response = authenticated_profile(required_role="organizer")
    if error_response:
        return error_response
    user, client, _ = context

    try:
        response = (
            client.table("events")
            .select(PUBLIC_EVENT_FIELDS)
            .eq("organizer_id", str(user.id))
            .execute()
        )
    except APIError as error:
        return database_error(error)

    events, error_response = with_registration_counts(response.data, client)
    if error_response:
        return error_response
    return jsonify(events)


@app.post("/api/events")
def create_event():
    context, error_response = authenticated_profile(required_role="organizer")
    if error_response:
        return error_response
    user, client, _ = context

    if not request.is_json:
        return jsonify({"error": "Request body must be JSON"}), 400
    changes, validation_error = normalize_event_payload(
        request.get_json(silent=True)
    )
    if validation_error:
        return jsonify({"error": validation_error}), 400
    if changes.get("status") not in {"draft", "upcoming"}:
        return jsonify({"error": "New events must be draft or upcoming"}), 400

    try:
        response = (
            client.table("events")
            .insert({"organizer_id": str(user.id), **changes})
            .select(PUBLIC_EVENT_FIELDS)
            .execute()
        )
    except APIError as error:
        if error.code == "42501":
            return jsonify({"error": "Only organizers can create events"}), 403
        return database_error(error)

    if not response.data:
        app.logger.error("Supabase insert returned no event row")
        return jsonify({"error": "Event could not be confirmed"}), 500
    events, error_response = with_registration_counts(response.data, client)
    if error_response:
        return error_response
    return jsonify(events[0]), 201


@app.patch("/api/events/<uuid:event_id>")
def update_event(event_id: UUID):
    context, error_response = authenticated_profile(required_role="organizer")
    if error_response:
        return error_response
    _, client, _ = context

    if not request.is_json:
        return jsonify({"error": "Request body must be JSON"}), 400
    changes, validation_error = normalize_event_payload(
        request.get_json(silent=True), partial=True
    )
    if validation_error:
        return jsonify({"error": validation_error}), 400

    try:
        response = client.rpc(
            "update_organizer_event",
            {"p_event_id": str(event_id), "p_changes": changes},
        ).execute()
    except APIError as error:
        return database_action_error(error)

    if not response.data:
        return jsonify({"error": "Event could not be confirmed"}), 500
    events, error_response = with_registration_counts(response.data, client)
    if error_response:
        return error_response
    return jsonify(events[0])


@app.delete("/api/events/<uuid:event_id>")
def delete_event(event_id: UUID):
    context, error_response = authenticated_profile(required_role="organizer")
    if error_response:
        return error_response
    user, client, _ = context

    try:
        event_response = (
            client.table("events")
            .select("id,organizer_id")
            .eq("id", str(event_id))
            .limit(1)
            .execute()
        )
        if not event_response.data:
            return jsonify({"error": "Event not found"}), 404
        if str(event_response.data[0]["organizer_id"]) != str(user.id):
            return jsonify({"error": "Only the event organizer can delete it"}), 403
        response = (
            client.table("events")
            .delete()
            .eq("id", str(event_id))
            .select("id")
            .execute()
        )
    except APIError as error:
        if error.code == "42501":
            return jsonify({"error": "Only the event organizer can delete it"}), 403
        return database_error(error)

    if not response.data:
        return jsonify({"error": "Event not found"}), 404
    return "", 204


@app.get("/api/me/registrations")
def list_my_registrations():
    context, error_response = authenticated_profile(required_role="student")
    if error_response:
        return error_response
    user, client, _ = context

    try:
        response = (
            client.table("registrations")
            .select(
                "id,user_id,event_id,created_at,"
                "events(id,title,capacity,status,description,category,starts_at,"
                "ends_at,venue,registration_deadline,banner_url)"
            )
            .eq("user_id", str(user.id))
            .execute()
        )
    except APIError as error:
        return database_error(error)

    return jsonify(response.data)


@app.get("/api/events/<uuid:event_id>/registrations")
def list_event_registrations(event_id: UUID):
    context, error_response = authenticated_profile(required_role="organizer")
    if error_response:
        return error_response
    user, client, _ = context
    event_id_text = str(event_id)

    try:
        event_response = (
            client.table("events")
            .select("id,organizer_id")
            .eq("id", event_id_text)
            .limit(1)
            .execute()
        )
        if not event_response.data:
            return jsonify({"error": "Event not found"}), 404
        if str(event_response.data[0].get("organizer_id")) != str(user.id):
            return jsonify({"error": "Only the event organizer can view attendees"}), 403

        response = (
            client.table("registrations")
            .select(
                "id,user_id,event_id,created_at,users(id,email)"
            )
            .eq("event_id", event_id_text)
            .execute()
        )
    except APIError as error:
        return database_error(error)

    return jsonify(response.data)


@app.delete("/api/registrations/<uuid:registration_id>")
def delete_registration(registration_id: UUID):
    context, error_response = authenticated_profile(required_role="student")
    if error_response:
        return error_response
    _, client, _ = context

    try:
        response = client.rpc(
            "deregister_from_event",
            {"p_registration_id": str(registration_id)},
        ).execute()
    except APIError as error:
        return database_action_error(error)

    if response.data is not True:
        return jsonify({"error": "Registration not found"}), 404
    return "", 204


@app.post("/api/registrations")
def create_registration():
    context, error_response = authenticated_profile(required_role="student")
    if error_response:
        return error_response
    user, client, _ = context

    if not request.is_json:
        return jsonify({"error": "Request body must be JSON"}), 400

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Request body must be a JSON object"}), 400

    event_id = payload.get("event_id")
    if not valid_uuid(event_id):
        return jsonify({"error": "event_id must be a valid UUID"}), 400

    supplied_user_id = payload.get("user_id")
    if supplied_user_id is not None:
        if not valid_uuid(supplied_user_id):
            return jsonify({"error": "user_id must be a valid UUID"}), 400
        if UUID(supplied_user_id) != UUID(str(user.id)):
            return jsonify({"error": "user_id must match the authenticated user"}), 403

    try:
        response = client.rpc(
            "register_for_event",
            {"p_event_id": event_id},
        ).execute()
    except APIError as error:
        return database_action_error(error)

    if not response.data:
        app.logger.error("Supabase registration RPC returned no registration row")
        return jsonify({"error": "Registration could not be confirmed"}), 500
    registration = (
        response.data[0] if isinstance(response.data, list) else response.data
    )
    return jsonify(registration), 201


if __name__ == "__main__":
    debug_enabled = os.environ.get("FLASK_DEBUG", "false").strip().lower() in {
        "1",
        "true",
        "yes",
    }
    app.run(debug=debug_enabled)
