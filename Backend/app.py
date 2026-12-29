import os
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
PUBLIC_EVENT_FIELDS = "id,organizer_id,title,capacity,status"


@app.after_request
def add_cors_headers(response):
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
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
        return jsonify(DEMO_EVENTS)

    try:
        response = supabase.table("events").select(PUBLIC_EVENT_FIELDS).execute()
    except APIError as error:
        return database_error(error)

    return jsonify(response.data)


@app.get("/api/events/<uuid:event_id>")
def get_event(event_id: UUID):
    if app.config["USE_LOCAL_DEMO_EVENTS"]:
        event = next(
            (item for item in DEMO_EVENTS if item["id"] == str(event_id)),
            None,
        )
        if event is None:
            return jsonify({"error": "Event not found"}), 404
        return jsonify(event)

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
    return jsonify(response.data[0])


@app.get("/api/me/registrations")
def list_my_registrations():
    context, error_response = authenticated_context()
    if error_response:
        return error_response
    user, client = context

    try:
        response = (
            client.table("registrations")
            .select("id,user_id,event_id,created_at")
            .eq("user_id", str(user.id))
            .execute()
        )
    except APIError as error:
        return database_error(error)

    return jsonify(response.data)


@app.get("/api/events/<uuid:event_id>/registrations")
def list_event_registrations(event_id: UUID):
    context, error_response = authenticated_context()
    if error_response:
        return error_response
    user, client = context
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
            .select("id,user_id,event_id,created_at")
            .eq("event_id", event_id_text)
            .execute()
        )
    except APIError as error:
        return database_error(error)

    return jsonify(response.data)


@app.post("/api/registrations")
def create_registration():
    context, error_response = authenticated_context()
    if error_response:
        return error_response
    user, client = context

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
        event_response = (
            client.table("events")
            .select("id, capacity")
            .eq("id", event_id)
            .limit(1)
            .execute()
        )
        if not event_response.data:
            return jsonify({"error": "Event not found"}), 404

        duplicate_response = (
            client.table("registrations")
            .select("id")
            .eq("user_id", str(user.id))
            .eq("event_id", event_id)
            .limit(1)
            .execute()
        )
        if duplicate_response.data:
            return jsonify({"error": "User is already registered for this event"}), 409

        capacity = event_response.data[0].get("capacity")
        if capacity is not None:
            registration_count = (
                client.table("registrations")
                .select("id", count="exact", head=True)
                .eq("event_id", event_id)
                .execute()
            )
            if registration_count.count is None:
                app.logger.error("Supabase did not return an exact registration count")
                return jsonify({"error": "Unable to verify event capacity"}), 500
            if registration_count.count >= capacity:
                return jsonify({"error": "Event is at capacity"}), 409

        response = (
            client.table("registrations")
            .insert({"user_id": str(user.id), "event_id": event_id})
            .select("*")
            .execute()
        )
    except APIError as error:
        if error.code == "23505":
            return jsonify({"error": "User is already registered for this event"}), 409
        if error.code == "23503":
            return jsonify({"error": "user_id or event_id does not exist"}), 400
        return database_error(error)

    if not response.data:
        app.logger.error("Supabase insert returned no registration row")
        return jsonify({"error": "Registration could not be confirmed"}), 500
    return jsonify(response.data[0]), 201


if __name__ == "__main__":
    debug_enabled = os.environ.get("FLASK_DEBUG", "false").strip().lower() in {
        "1",
        "true",
        "yes",
    }
    app.run(debug=debug_enabled)
