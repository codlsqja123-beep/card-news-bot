"""Instagram API (Instagram 로그인 방식, graph.instagram.com) 캐러셀 발행."""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx


class InstagramError(RuntimeError):
    pass


class TokenStore:
    """장기 토큰(60일)을 파일에 보관하고 갱신한다. 처음엔 .env 값을 쓴다."""

    def __init__(self, path: Path, initial_token: str):
        self.path = path
        self._initial = initial_token

    def load(self) -> dict:
        """연장된 토큰이 있으면 그것을, .env 토큰이 새로 바뀌었으면 .env 것을 쓴다."""
        if self.path.exists():
            data = json.loads(self.path.read_text())
            if data.get("env_token") in (None, self._initial):
                return data
        return {"access_token": self._initial, "refreshed_at": None}

    @property
    def token(self) -> str:
        return self.load()["access_token"]

    def save(self, token: str, expires_in: int | None) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({
            "access_token": token,
            "env_token": self._initial,   # 어떤 .env 토큰에서 연장된 것인지
            "expires_in": expires_in,
            "refreshed_at": datetime.now(timezone.utc).isoformat(),
        }))
        self.path.chmod(0o600)


class InstagramClient:
    def __init__(self, tokens: TokenStore, user_id: str = "", version: str = "v27.0",
                 http: httpx.Client | None = None, poll_interval: float = 3.0, poll_timeout: float = 300.0,
                 ai_label: bool = False):
        self.tokens = tokens
        self.user_id = user_id
        self.base = f"https://graph.instagram.com/{version}"
        self.http = http or httpx.Client(timeout=60)
        self.poll_interval = poll_interval
        self.poll_timeout = poll_timeout
        self.ai_label = ai_label

    # ---- 저수준 ----
    def _request(self, method: str, url: str, **params) -> dict:
        params["access_token"] = self.tokens.token
        if method == "GET":
            r = self.http.get(url, params=params)
        else:
            r = self.http.post(url, data=params)
        try:
            data = r.json()
        except ValueError:
            raise InstagramError(f"HTTP {r.status_code}: {r.text[:300]}")
        if r.status_code >= 400 or "error" in data:
            err = data.get("error", {})
            raise InstagramError(f"{err.get('message', r.text[:300])} (code {err.get('code')}, subcode {err.get('error_subcode')})")
        return data

    # ---- 계정 ----
    def me(self) -> dict:
        """{'user_id': ..., 'username': ...}"""
        data = self._request("GET", f"{self.base}/me", fields="user_id,username")
        info = data["data"][0] if "data" in data else data
        if not self.user_id:
            self.user_id = str(info["user_id"])
        return info

    def _uid(self) -> str:
        if not self.user_id:
            self.me()
        return self.user_id

    def publishing_limit(self) -> dict:
        return self._request("GET", f"{self.base}/{self._uid()}/content_publishing_limit", fields="quota_usage,config")

    def refresh_token(self) -> int | None:
        """장기 토큰을 60일 연장. 발급 24시간 이후, 만료 전이어야 한다."""
        data = self._request("GET", "https://graph.instagram.com/refresh_access_token", grant_type="ig_refresh_token")
        self.tokens.save(data["access_token"], data.get("expires_in"))
        return data.get("expires_in")

    # ---- 발행 ----
    def _create_container(self, **params) -> str:
        if self.ai_label:
            params["is_ai_generated"] = "true"
        return self._request("POST", f"{self.base}/{self._uid()}/media", **params)["id"]

    def _wait_ready(self, container_id: str) -> None:
        deadline = time.monotonic() + self.poll_timeout
        while True:
            status = self._request("GET", f"{self.base}/{container_id}", fields="status_code").get("status_code")
            if status in ("FINISHED", "PUBLISHED"):
                return
            if status in ("ERROR", "EXPIRED"):
                raise InstagramError(f"미디어 처리 실패: {container_id} 상태 {status}")
            if time.monotonic() > deadline:
                raise InstagramError(f"미디어 처리 시간 초과: {container_id} 상태 {status}")
            time.sleep(self.poll_interval)

    def publish_carousel(self, image_urls: list[str], caption: str) -> str:
        """공개 JPEG URL 2~20개로 캐러셀을 올리고 게시물 ID를 돌려준다."""
        if not 2 <= len(image_urls) <= 20:
            raise InstagramError(f"캐러셀은 2~20장이어야 합니다 (지금 {len(image_urls)}장).")
        children = [self._create_container(image_url=u, is_carousel_item="true") for u in image_urls]
        for c in children:
            self._wait_ready(c)
        carousel = self._create_container(media_type="CAROUSEL", children=",".join(children), caption=caption)
        self._wait_ready(carousel)
        return self._request("POST", f"{self.base}/{self._uid()}/media_publish", creation_id=carousel)["id"]

    def publish_single(self, image_url: str, caption: str) -> str:
        container = self._create_container(image_url=image_url, caption=caption)
        self._wait_ready(container)
        return self._request("POST", f"{self.base}/{self._uid()}/media_publish", creation_id=container)["id"]

    def publish(self, image_urls: list[str], caption: str) -> str:
        """1장이면 단일 게시물, 2~20장이면 캐러셀."""
        if len(image_urls) == 1:
            return self.publish_single(image_urls[0], caption)
        return self.publish_carousel(image_urls, caption)

    def permalink(self, media_id: str) -> str:
        try:
            return self._request("GET", f"{self.base}/{media_id}", fields="permalink").get("permalink", "")
        except InstagramError:
            return ""
