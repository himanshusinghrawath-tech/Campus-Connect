import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault("SUPABASE_URL", "http://localhost:54321")
os.environ.setdefault("SUPABASE_PUBLISHABLE_KEY", "test-key")

import app


EVENT_ID = "123e4567-e89b-12d3-a456-426614174000"
USER_ID = "123e4567-e89b-12d3-a456-426614174001"
REGISTRATION_ID = "123e4567-e89b-12d3-a456-426614174002"
OTHER_USER_ID = "123e4567-e89b-12d3-a456-426614174003"


class FakeQuery:
    def __init__(self, database, table_name):
        self.database = database
        self.table_name = table_name
        self.filters = {}
        self.selected = None
        self.count_mode = None
        self.inserted = None

    def select(self, fields="*", count=None, head=False):
        self.selected = fields
        self.count_mode = count
        return self

    def eq(self, field, value):
        self.filters[field] = value
        return self

    def limit(self, _value):
        return self

    def insert(self, payload):
        self.inserted = payload
        return self

    def project(self, data):
        if self.selected in (None, "*"):
            return data
        fields = {field.strip() for field in self.selected.split(",")}
        return [
            {key: value for key, value in row.items() if key in fields}
            for row in data
        ]

    def execute(self):
        if self.table_name == "events":
            if self.filters:
                data = (
                    [
                        {
                            "id": EVENT_ID,
                            "organizer_id": self.database.organizer_id,
                            "title": "Campus event",
                            "capacity": self.database.capacity,
                            "status": "published",
                            "internal_note": "not public",
                        }
                    ]
                    if self.database.event_exists
                    else []
                )
            else:
                data = (
                    [
                        {
                            "id": EVENT_ID,
                            "organizer_id": self.database.organizer_id,
                            "title": "Campus event",
                            "capacity": self.database.capacity,
                            "status": "published",
                            "internal_note": "not public",
                        }
                    ]
                    if self.database.event_exists
                    else []
                )
            return SimpleNamespace(data=self.project(data))

        if self.table_name == "registrations":
            if self.inserted is not None:
                self.database.insert_calls += 1
                return SimpleNamespace(
                    data=[
                        {
                            "id": REGISTRATION_ID,
                            "created_at": "2026-12-29T00:00:00Z",
                            **self.inserted,
                        }
                    ]
                )
            if self.count_mode == "exact":
                return SimpleNamespace(
                    data=None, count=self.database.registration_count
                )
            if len(self.filters) == 2:
                data = [{"id": REGISTRATION_ID}] if self.database.duplicate else []
                return SimpleNamespace(data=self.project(data))
            data = [
                registration
                for registration in self.database.registrations
                if all(
                    registration.get(field) == value
                    for field, value in self.filters.items()
                )
            ]
            return SimpleNamespace(data=self.project(data))
        return SimpleNamespace(data=[])


class FakeAuth:
    def get_user(self, token):
        if token != "valid-token":
            raise app.AuthApiError("Invalid token", 401, "invalid_jwt")
        return SimpleNamespace(user=SimpleNamespace(id=USER_ID))


class FakePostgrest:
    def auth(self, token):
        self.token = token
        return self


class FakeSupabase:
    def __init__(
        self,
        *,
        capacity=10,
        registration_count=1,
        duplicate=False,
        event_exists=True,
        organizer_id=USER_ID,
    ):
        self.capacity = capacity
        self.registration_count = registration_count
        self.duplicate = duplicate
        self.event_exists = event_exists
        self.organizer_id = organizer_id
        self.registrations = [
            {
                "id": REGISTRATION_ID,
                "user_id": USER_ID,
                "event_id": EVENT_ID,
                "created_at": "2026-12-29T00:00:00Z",
            }
        ]
        self.insert_calls = 0
        self.auth = FakeAuth()
        self.postgrest = FakePostgrest()

    def table(self, name):
        return FakeQuery(self, name)


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.database = FakeSupabase()
        app.supabase = self.database
        app.app.config["USE_LOCAL_DEMO_EVENTS"] = False
        self.client_factory = patch.object(
            app, "create_client", return_value=self.database
        )
        self.client_factory.start()
        self.addCleanup(self.client_factory.stop)
        self.client = app.app.test_client()

    def test_browse_events_is_public_and_allows_any_origin(self):
        response = self.client.get(
            "/api/events", headers={"Origin": "https://frontend.example"}
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json[0]["id"], EVENT_ID)
        self.assertEqual(
            set(response.json[0]),
            {"id", "organizer_id", "title", "capacity", "status"},
        )
        self.assertEqual(response.headers["Access-Control-Allow-Origin"], "*")
        self.assertNotIn("Access-Control-Allow-Credentials", response.headers)

    def test_local_demo_events_match_the_event_api_contract(self):
        app.app.config["USE_LOCAL_DEMO_EVENTS"] = True

        response = self.client.get("/api/events")
        event = response.json[0]
        detail = self.client.get(f"/api/events/{event['id']}")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json), 4)
        self.assertEqual(event["title"], "Python Workshop")
        self.assertEqual(
            set(event),
            {"capacity", "id", "organizer_id", "status", "title"},
        )
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json, event)

    def test_cors_preflight_allows_cross_origin_api_requests(self):
        response = self.client.options(
            "/api/events",
            headers={
                "Origin": "https://frontend.example",
                "Access-Control-Request-Method": "GET",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Access-Control-Allow-Origin"], "*")
        self.assertIn("GET", response.headers["Access-Control-Allow-Methods"])
        self.assertIn(
            "Authorization", response.headers["Access-Control-Allow-Headers"]
        )

    def test_homepage_lists_user_emails(self):
        app.app.config["USE_LOCAL_DEMO_EVENTS"] = True
        response = self.client.get("/")
        body = response.get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn("<h1>Users</h1>", body)
        self.assertIn("demo.organizer@example.com", body)
        self.assertIn("demo.user035@example.com", body)
        self.assertEqual(body.count("<li>"), 35)
        self.assertIn("<li>", body)

    def test_homepage_returns_service_status_without_demo_mode(self):
        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json, {"service": "Campus Connect API"})

    def test_api_health_remains_available(self):
        response = self.client.get("/api/health")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json, {"service": "Campus Connect API"})

    def test_event_page_and_missing_event(self):
        detail = self.client.get(f"/events/{EVENT_ID}")
        self.assertEqual(detail.status_code, 200)
        self.assertIn("Campus event", detail.get_data(as_text=True))

        self.database.event_exists = False
        missing_event = self.client.get(f"/events/{EVENT_ID}")

        self.assertEqual(missing_event.status_code, 404)

    def test_missing_event_returns_404(self):
        self.database.event_exists = False

        response = self.client.get(f"/api/events/{EVENT_ID}")

        self.assertEqual(response.status_code, 404)

    def test_get_event_returns_public_fields_only(self):
        response = self.client.get(f"/api/events/{EVENT_ID}")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["id"], EVENT_ID)
        self.assertNotIn("internal_note", response.json)
        self.assertNotIn("email", response.json)

    def test_private_and_write_routes_require_bearer_auth(self):
        attendee_list = self.client.get(
            f"/api/events/{EVENT_ID}/registrations"
        )
        my_registrations = self.client.get("/api/me/registrations")
        create_registration = self.client.post(
            "/api/registrations", json={"event_id": EVENT_ID}
        )

        self.assertEqual(attendee_list.status_code, 401)
        self.assertEqual(my_registrations.status_code, 401)
        self.assertEqual(create_registration.status_code, 401)

    def test_invalid_bearer_token_is_rejected(self):
        response = self.client.get(
            "/api/me/registrations",
            headers={"Authorization": "Bearer invalid-token"},
        )

        self.assertEqual(response.status_code, 401)

    def test_user_can_list_only_own_registrations(self):
        response = self.client.get(
            "/api/me/registrations",
            headers={"Authorization": "Bearer valid-token"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json[0]["user_id"], USER_ID)
        self.assertEqual(response.json[0]["event_id"], EVENT_ID)

    def test_only_event_organizer_can_list_attendees(self):
        headers = {"Authorization": "Bearer valid-token"}
        allowed = self.client.get(
            f"/api/events/{EVENT_ID}/registrations", headers=headers
        )
        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(allowed.json[0]["user_id"], USER_ID)

        self.database.organizer_id = OTHER_USER_ID
        denied = self.client.get(
            f"/api/events/{EVENT_ID}/registrations", headers=headers
        )
        self.assertEqual(denied.status_code, 403)

    def test_registration_returns_201_for_valid_request(self):
        response = self.client.post(
            "/api/registrations",
            json={"user_id": USER_ID, "event_id": EVENT_ID},
            headers={"Authorization": "Bearer valid-token"},
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json["user_id"], USER_ID)
        self.assertEqual(self.database.insert_calls, 1)

    def test_duplicate_and_full_event_return_409_without_insert(self):
        self.database.duplicate = True
        duplicate = self.client.post(
            "/api/registrations",
            json={"user_id": USER_ID, "event_id": EVENT_ID},
            headers={"Authorization": "Bearer valid-token"},
        )
        self.assertEqual(duplicate.status_code, 409)

        self.database.duplicate = False
        self.database.capacity = 1
        self.database.registration_count = 1
        full = self.client.post(
            "/api/registrations",
            json={"user_id": USER_ID, "event_id": EVENT_ID},
            headers={"Authorization": "Bearer valid-token"},
        )
        self.assertEqual(full.status_code, 409)
        self.assertEqual(self.database.insert_calls, 0)

    def test_registration_rejects_invalid_json_and_ids(self):
        invalid_json = self.client.post(
            "/api/registrations",
            data="{",
            content_type="application/json",
            headers={"Authorization": "Bearer valid-token"},
        )
        invalid_id = self.client.post(
            "/api/registrations",
            json={"user_id": "not-a-uuid", "event_id": EVENT_ID},
            headers={"Authorization": "Bearer valid-token"},
        )

        self.assertEqual(invalid_json.status_code, 400)
        self.assertEqual(invalid_id.status_code, 400)

    def test_registration_cannot_be_created_for_another_user(self):
        response = self.client.post(
            "/api/registrations",
            json={"user_id": OTHER_USER_ID, "event_id": EVENT_ID},
            headers={"Authorization": "Bearer valid-token"},
        )

        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.database.insert_calls, 0)


if __name__ == "__main__":
    unittest.main()
