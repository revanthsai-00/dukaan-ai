import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.security import ApiProtectionMiddleware


class ApiProtectionTests(unittest.TestCase):
    def make_client(self, *, token="owner-secret-token-that-is-long-enough", ai_limit=12):
        app = FastAPI()
        app.add_middleware(
            ApiProtectionMiddleware,
            access_token=token,
            general_limit=120,
            ai_limit=ai_limit,
            window_seconds=60,
        )

        @app.get("/api/auth/status")
        def auth_status():
            return {"required": True}

        @app.get("/api/health")
        def health():
            return {"status": "ok"}

        @app.get("/api/private")
        def private():
            return {"shop": "private"}

        @app.post("/api/assistant/command")
        def assistant():
            return {"intent": "unknown"}

        @app.post("/api/inventory/receive")
        def inventory_receive():
            return {"items": []}

        return TestClient(app)

    def test_protected_api_requires_bearer_token_but_health_and_status_are_public(self):
        with self.make_client() as client:
            self.assertEqual(client.get("/api/health").status_code, 200)
            self.assertEqual(client.get("/api/auth/status").json(), {"required": True})
            rejected = client.get("/api/private")
            self.assertEqual(rejected.status_code, 401)
            accepted = client.get(
                "/api/private",
                headers={"Authorization": "Bearer owner-secret-token-that-is-long-enough"},
            )
            self.assertEqual(accepted.status_code, 200)

    def test_ai_endpoint_has_a_lower_rate_limit(self):
        with self.make_client(ai_limit=1) as client:
            headers = {"Authorization": "Bearer owner-secret-token-that-is-long-enough"}
            first = client.post("/api/assistant/command", headers=headers)
            limited = client.post("/api/inventory/receive", headers=headers)

        self.assertEqual(first.status_code, 200)
        self.assertEqual(limited.status_code, 429)
        self.assertIn("Retry-After", limited.headers)


if __name__ == "__main__":
    unittest.main()
