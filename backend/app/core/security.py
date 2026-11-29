import hmac
import math
import threading
import time

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response


class InMemoryRateLimiter:
    def __init__(self) -> None:
        self._windows: dict[tuple[str, str], tuple[int, float]] = {}
        self._lock = threading.Lock()

    def retry_after(self, key: tuple[str, str], limit: int, window_seconds: int) -> int | None:
        now = time.monotonic()
        with self._lock:
            count, reset_at = self._windows.get(key, (0, now + window_seconds))
            if now >= reset_at:
                count, reset_at = 0, now + window_seconds
            if count >= limit:
                return max(1, math.ceil(reset_at - now))
            self._windows[key] = (count + 1, reset_at)
            if len(self._windows) > 10_000:
                self._windows = {
                    window_key: window
                    for window_key, window in self._windows.items()
                    if window[1] > now
                }
        return None


class ApiProtectionMiddleware(BaseHTTPMiddleware):
    def __init__(
        self,
        app,
        *,
        access_token: str,
        general_limit: int = 120,
        ai_limit: int = 12,
        window_seconds: int = 60,
    ) -> None:
        super().__init__(app)
        self.access_token = access_token
        self.general_limit = general_limit
        self.ai_limit = ai_limit
        self.window_seconds = window_seconds
        self.limiter = InMemoryRateLimiter()

    async def dispatch(self, request: Request, call_next) -> Response:
        path = request.url.path
        if not path.startswith("/api/") or request.method == "OPTIONS":
            return await call_next(request)

        client_host = request.client.host if request.client else "unknown"
        ai_endpoint = path in {
            "/api/assistant/command",
            "/api/khata/query",
            "/api/sales/voice",
            "/api/inventory/receive",
        } or path.startswith("/api/khata/conversation")
        limit = self.ai_limit if ai_endpoint else self.general_limit
        retry_after = self.limiter.retry_after(
            (client_host, "ai" if ai_endpoint else "general"),
            limit,
            self.window_seconds,
        )
        if retry_after is not None:
            return JSONResponse(
                status_code=429,
                content={"detail": "Too many requests. Please wait before trying again."},
                headers={"Retry-After": str(retry_after)},
            )

        public_endpoint = path in {"/api/health", "/api/auth/status"}
        if self.access_token and not public_endpoint:
            expected = f"Bearer {self.access_token}"
            supplied = request.headers.get("authorization", "")
            if not hmac.compare_digest(supplied, expected):
                return JSONResponse(
                    status_code=401,
                    content={"detail": "Shop access token is missing or invalid."},
                    headers={"WWW-Authenticate": "Bearer"},
                )

        return await call_next(request)
