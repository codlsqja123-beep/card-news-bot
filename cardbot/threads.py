"""Threads API 게시 (graph.threads.com).

인스타와 같은 2단계 방식: 컨테이너 생성 → 상태 FINISHED 확인 → threads_publish.
- 글자 수 500자 제한 (이모지는 UTF-8 바이트 수로 계산됨)
- 주제 태그는 게시물당 1개만 → 첫 번째 해시태그를 topic_tag로 사용
"""
from __future__ import annotations

import time

import httpx

from .instagram import TokenStore

TEXT_LIMIT = 500
BASE = "https://graph.threads.com"


class ThreadsError(RuntimeError):
    pass


def _weight(ch: str) -> int:
    """이모지 등 확장 문자는 UTF-8 바이트 수만큼 센다 (Threads 문서 기준)."""
    o = ord(ch)
    if o >= 0x1F000 or 0x2600 <= o <= 0x27BF or o in (0x200D, 0xFE0F):
        return len(ch.encode("utf-8"))
    return 1


def text_length(text: str) -> int:
    return sum(_weight(c) for c in text)


def fit_text(text: str, limit: int = TEXT_LIMIT) -> str:
    text = text.strip()
    if text_length(text) <= limit:
        return text
    out, used = [], 0
    for c in text:
        w = _weight(c)
        if used + w > limit - 1:
            break
        out.append(c)
        used += w
    return "".join(out).rstrip() + "…"


def topic_tag(hashtags: list[str]) -> str:
    """첫 해시태그 → topic_tag (1~50자, 마침표·& 불가)."""
    for t in hashtags:
        tag = t.lstrip("#").replace(".", "").replace("&", "").strip()[:50]
        if tag:
            return tag
    return ""


class ThreadsClient:
    def __init__(self, tokens: TokenStore, user_id: str = "", version: str = "v1.0",
                 http: httpx.Client | None = None, poll_interval: float = 3.0, poll_timeout: float = 300.0):
        self.tokens = tokens
        self.user_id = user_id
        self.base = f"{BASE}/{version}"
        self.http = http or httpx.Client(timeout=60)
        self.poll_interval = poll_interval
        self.poll_timeout = poll_timeout

    def _request(self, method: str, url: str, **params) -> dict:
        params["access_token"] = self.tokens.token
        r = self.http.get(url, params=params) if method == "GET" else self.http.post(url, data=params)
        try:
            data = r.json()
        except ValueError:
            raise ThreadsError(f"HTTP {r.status_code}: {r.text[:300]}")
        if r.status_code >= 400 or "error" in data:
            err = data.get("error", {})
            raise ThreadsError(f"{err.get('message', r.text[:300])} (code {err.get('code')}, subcode {err.get('error_subcode')})")
        return data

    def me(self) -> dict:
        info = self._request("GET", f"{self.base}/me", fields="id,username")
        if not self.user_id:
            self.user_id = str(info["id"])
        return info

    def _uid(self) -> str:
        if not self.user_id:
            self.me()
        return self.user_id

    def publishing_limit(self) -> dict:
        return self._request("GET", f"{self.base}/{self._uid()}/threads_publishing_limit", fields="quota_usage,config")

    def refresh_token(self) -> int | None:
        data = self._request("GET", f"{BASE}/refresh_access_token", grant_type="th_refresh_token")
        self.tokens.save(data["access_token"], data.get("expires_in"))
        return data.get("expires_in")

    def _create(self, **params) -> str:
        return self._request("POST", f"{self.base}/{self._uid()}/threads", **params)["id"]

    def _wait_ready(self, container_id: str) -> None:
        deadline = time.monotonic() + self.poll_timeout
        while True:
            data = self._request("GET", f"{self.base}/{container_id}", fields="status,error_message")
            status = data.get("status")
            if status in ("FINISHED", "PUBLISHED"):
                return
            if status in ("ERROR", "EXPIRED"):
                raise ThreadsError(f"미디어 처리 실패: {status} {data.get('error_message', '')}".strip())
            if time.monotonic() > deadline:
                raise ThreadsError(f"미디어 처리 시간 초과: {container_id} 상태 {status}")
            time.sleep(self.poll_interval)

    def publish(self, image_urls: list[str], text: str, hashtags: list[str] | None = None) -> str:
        """이미지 1장이면 단일 게시물, 2~20장이면 캐러셀. 게시물 ID를 돌려준다."""
        if not 1 <= len(image_urls) <= 20:
            raise ThreadsError(f"이미지는 1~20장이어야 합니다 (지금 {len(image_urls)}장).")
        extra = {"text": fit_text(text)} if text.strip() else {}
        if tag := topic_tag(hashtags or []):
            extra["topic_tag"] = tag
        if len(image_urls) == 1:
            container = self._create(media_type="IMAGE", image_url=image_urls[0], **extra)
        else:
            children = [self._create(media_type="IMAGE", image_url=u, is_carousel_item="true") for u in image_urls]
            for c in children:
                self._wait_ready(c)
            container = self._create(media_type="CAROUSEL", children=",".join(children), **extra)
        self._wait_ready(container)
        return self._request("POST", f"{self.base}/{self._uid()}/threads_publish", creation_id=container)["id"]

    def permalink(self, media_id: str) -> str:
        try:
            return self._request("GET", f"{self.base}/{media_id}", fields="permalink").get("permalink", "")
        except ThreadsError:
            return ""
