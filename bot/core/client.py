"""HTTP-клиент для игровых серверов DatsTeam.

Токен, базовый URL и имя заголовка берутся из .env, чтобы один клиент подходил
и для Snake3D, и для DatsEscape (у каждой игры свой заголовок авторизации).
"""
from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass
from typing import Any

import requests
from dotenv import load_dotenv


@dataclass
class ApiResult:
    status: int
    data: Any
    elapsed_ms: float
    error: str | None = None


class RateLimiter:
    """Не больше `rate` запросов за скользящее окно `per` секунд.

    DatsEscape банит/режет за >3 запросов в секунду на токен, поэтому лимит
    проверяется перед каждым запросом, включая повторы."""

    def __init__(self, rate: int, per: float = 1.0):
        self.rate, self.per = rate, per
        self._times: list[float] = []
        self._lock = threading.Lock()

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            self._times = [t for t in self._times if now - t < self.per]
            if len(self._times) >= self.rate:
                time.sleep(self.per - (now - self._times[0]) + 0.01)
                now = time.monotonic()
                self._times = [t for t in self._times if now - t < self.per]
            self._times.append(now)


class GameClient:
    def __init__(self, base_url: str | None = None, token: str | None = None,
                 auth_header: str | None = None, timeout: float = 2.0, retries: int = 2,
                 rate_limit: int | None = None):
        load_dotenv()
        self.base_url = (base_url or os.environ.get("DATS_BASE_URL", "")).rstrip("/")
        token = token or os.environ.get("DATS_TOKEN", "")
        if not self.base_url or not token:
            raise RuntimeError("DATS_BASE_URL и DATS_TOKEN должны быть заданы в .env")
        header = auth_header or os.environ.get("DATS_AUTH_HEADER", "X-Auth-Token")
        self.timeout = timeout
        self.retries = retries
        self.session = requests.Session()
        self.session.headers.update({header: token, "Content-Type": "application/json"})
        rate = rate_limit if rate_limit is not None else int(os.environ.get("DATS_RATE_LIMIT", "0") or 0)
        self.limiter = RateLimiter(rate) if rate > 0 else None

    def request(self, method: str, path: str, json: Any = None) -> ApiResult:
        url = f"{self.base_url}{path}"
        last_error = None
        for attempt in range(self.retries + 1):
            if self.limiter:
                self.limiter.wait()
            t0 = time.perf_counter()
            try:
                r = self.session.request(method, url, json=json, timeout=self.timeout)
                elapsed = (time.perf_counter() - t0) * 1000
                try:
                    data = r.json()
                except ValueError:
                    data = r.text
                if r.status_code == 429 or r.status_code >= 500:
                    last_error = f"HTTP {r.status_code}"
                    time.sleep(0.1 * (attempt + 1))
                    continue
                return ApiResult(r.status_code, data, elapsed,
                                 None if r.ok else f"HTTP {r.status_code}")
            except requests.RequestException as e:
                last_error = repr(e)
                time.sleep(0.1 * (attempt + 1))
        return ApiResult(0, None, 0.0, last_error)

    def get(self, path: str) -> ApiResult:
        return self.request("GET", path)

    def post(self, path: str, json: Any = None) -> ApiResult:
        return self.request("POST", path, json=json)
