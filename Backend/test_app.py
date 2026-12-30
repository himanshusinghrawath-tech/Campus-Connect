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
        self.delete_requested = False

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

    def delete(self):
        self.delete_requested = True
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
        if self.table_name == "users":
            data = (
                [
                    {
                        "id": USER_ID,
                        "email": "student@example.com",
                        "role": self.database.profile_role,
                    }
                ]
                if self.filters.get("id") == USER_ID
                else []
            )
            return SimpleNamespace(data=self.project(data))

        if self.table_name == "events":
            event = {
                "id": EVENT_ID,
                "organizer_id": self.database.organizer_id,
                "title": "Campus event",
                "capacity": self.database.capacity,
                "status": self.database.event_status,
                "description": None,
                "category": None,
                "starts_at": None,
                "ends_at": None,
                "venue": None,
                "registration_deadline": None,
                "banner_url": None,
                "internal_note": "not public",
            }
            if self.inserted is not None:
                event.update(self.inserted)
                self.database.created_event = event
                self.database.event_exists = True
            matches = all(
                event.get(field) == value
                for field, value in self.filters.items()
            )
            data = [event] if self.database.event_exists and matches else []
            if self.delete_requested and data:
                self.database.event_exists = False
                data = [{"id": EVENT_ID}]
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
        profile_role="student",
        event_status="published",
    ):
        self.capacity = capacity
        self.registration_count = registration_count
        self.duplicate = duplicate
        self.event_exists = event_exists
        self.organizer_id = organizer_id
        self.profile_role = profile_role
        self.event_status = event_status
        self.created_event = None
        self.registrations = [
            {
                "id": REGISTRATION_ID,
                "user_id": USER_ID,
                "event_id": EVENT_ID,
                "created_at": "2026-12-29T00:00:00Z",
            }
        ]
        self.insert_calls = 0
        self.rpc_calls = {}
        self.auth = FakeAuth()
        self.postgrest = FakePostgrest()

    def table(self, name):
        return FakeQuery(self, name)

    def rpc(self, name, params):
        self.rpc_calls[name] = params
        return FakeRpc(self, name, params)


class FakeRpc:
    def __init__(self, database, name, params):
        self.database = database
        self.name = name
        self.params = params

    def execute(self):
        if self.name == "get_event_registration_counts":
            return SimpleNamespace(
                data=[
                    {
                        "event_id": event_id,
                        "registration_count": self.database.registration_count,
                    }
                    for event_id in self.params["p_event_ids"]
                ]
            )
        if self.name == "register_for_event":
            if not self.database.event_exists:
                raise app.APIError(
                    {"code": "P0002", "message": "event_not_found"}
                )
            if self.database.event_status not in {"upcoming", "published"}:
                raise app.APIError(
                    {"code": "P0001", "message": "event_closed"}
                )
            if self.database.duplicate:
                raise app.APIError(
                    {"code": "23505", "message": "already_registered"}
                )
            if self.database.registration_count >= self.database.capacity:
                raise app.APIError({"code": "P0001", "message": "event_full"})
            self.database.insert_calls += 1
            return SimpleNamespace(
                data=[
                    {
                        "id": REGISTRATION_ID,
                        "created_at": "2026-12-29T00:00:00Z",
                        "user_id": USER_ID,
                        "event_id": self.params["p_event_id"],
                    }
                ]
            )
        if self.name == "deregister_from_event":
            return SimpleNamespace(data=True)
        if self.name == "update_organizer_event":
            changes = self.params["p_changes"]
            if (
                "capacity" in changes
                and changes["capacity"] < self.database.registration_count
            ):
                raise app.APIError(
                    {
                        "code": "P0001",
                        "message": "capacity_below_registrations",
                    }
                )
            event = {
                "id": EVENT_ID,
                "organizer_id": self.database.organizer_id,
                "title": "Campus event",
                "capacity": self.database.capacity,
                "status": self.database.event_status,
                **changes,
            }
            self.database.capacity = event["capacity"]
            self.database.event_status = event["status"]
            return SimpleNamespace(data=[event])
        raise AssertionError(f"Unexpected RPC call: {self.name}")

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
            {
                "id",
                "organizer_id",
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
                "registration_count",
            },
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
            {
                "capacity",
                "id",
                "organizer_id",
                "status",
                "title",
                "registration_count",
            },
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
        self.assertIn("Content-Type", response.headers["Access-Control-Allow-Headers"])
        self.assertIn("PATCH", response.headers["Access-Control-Allow-Methods"])
        self.assertIn("DELETE", response.headers["Access-Control-Allow-Methods"])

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

    def test_profile_requires_authentication_and_returns_database_role(self):
        unauthorized = self.client.get("/api/me")
        self.assertEqual(unauthorized.status_code, 401)

        response = self.client.get(
            "/api/me", headers={"Authorization": "Bearer valid-token"}
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["id"], USER_ID)
        self.assertEqual(response.json["role"], "student")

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
        self.database.profile_role = "organizer"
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
        self.assertEqual(
            self.database.rpc_calls["register_for_event"]["p_event_id"], EVENT_ID
        )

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

    def test_organizer_can_create_and_update_owned_events(self):
        self.database.profile_role = "organizer"
        headers = {"Authorization": "Bearer valid-token"}
        created = self.client.post(
            "/api/events",
            json={
                "title": "Campus workshop",
                "capacity": 24,
                "category": "Technology",
                "starts_at": "2027-01-10T18:00:00Z",
            },
            headers=headers,
        )

        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.json["organizer_id"], USER_ID)
        self.assertEqual(created.json["title"], "Campus workshop")

        updated = self.client.patch(
            f"/api/events/{EVENT_ID}",
            json={"status": "closed"},
            headers=headers,
        )

        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json["status"], "closed")
        self.assertEqual(
            self.database.rpc_calls["update_organizer_event"]["p_changes"],
            {"status": "closed"},
        )

    def test_student_cannot_manage_events_and_invalid_event_data_is_rejected(self):
        headers = {"Authorization": "Bearer valid-token"}
        denied = self.client.post(
            "/api/events",
            json={"title": "Not allowed"},
            headers=headers,
        )
        self.database.profile_role = "organizer"
        invalid = self.client.post(
            "/api/events",
            json={"title": "", "capacity": 0},
            headers=headers,
        )

        self.assertEqual(denied.status_code, 403)
        self.assertEqual(invalid.status_code, 400)
        self.assertIsNone(self.database.created_event)

    def test_student_can_deregister_and_closed_event_rejects_registration(self):
        headers = {"Authorization": "Bearer valid-token"}
        deregistered = self.client.delete(
            f"/api/registrations/{REGISTRATION_ID}", headers=headers
        )
        self.assertEqual(deregistered.status_code, 204)

        self.database.event_status = "closed"
        response = self.client.post(
            "/api/registrations",
            json={"event_id": EVENT_ID},
            headers=headers,
        )
        self.assertEqual(response.status_code, 409)

    def test_organizer_can_delete_owned_event_and_capacity_cannot_be_lowered(self):
        self.database.profile_role = "organizer"
        self.database.registration_count = 2
        headers = {"Authorization": "Bearer valid-token"}
        too_small = self.client.patch(
            f"/api/events/{EVENT_ID}",
            json={"capacity": 1},
            headers=headers,
        )
        self.assertEqual(too_small.status_code, 409)

        deleted = self.client.delete(f"/api/events/{EVENT_ID}", headers=headers)

        self.assertEqual(deleted.status_code, 204)
        self.assertFalse(self.database.event_exists)


if __name__ == "__main__":
    unittest.main()
