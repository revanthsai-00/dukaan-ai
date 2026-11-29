import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.security import ApiRateLimitMiddleware


class ApiRateLimitTests(unittest.TestCase):
    def make_client(self, *, ai_limit=12):
        app = FastAPI()
        app.add_middleware(
            ApiRateLimitMiddleware,
            general_limit=120,
            ai_limit=ai_limit,
            window_seconds=60,
        )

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

    def test_api_is_available_without_an_access_token(self):
        with self.make_client() as client:
            self.assertEqual(client.get("/api/health").status_code, 200)
            self.assertEqual(client.get("/api/private").status_code, 200)

    def test_ai_endpoint_has_a_lower_rate_limit(self):
        with self.make_client(ai_limit=1) as client:
            first = client.post("/api/assistant/command")
            limited = client.post("/api/inventory/receive")

        self.assertEqual(first.status_code, 200)
        self.assertEqual(limited.status_code, 429)
        self.assertIn("Retry-After", limited.headers)


if __name__ == "__main__":
    unittest.main()
