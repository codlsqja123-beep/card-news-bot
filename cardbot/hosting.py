"""이미지 공개 URL 만들기. 인스타 API는 파일이 아니라 공개 URL을 받아 직접 내려받는다.

기본은 Cloudinary(무료 플랜으로 충분). 다른 저장소를 쓰려면 upload_images와 같은
모양(경로 목록 → URL 목록)의 함수를 만들어 bot.py에서 바꿔 끼우면 된다.
"""
from __future__ import annotations

import hashlib
import time
from pathlib import Path

import httpx


class HostingError(RuntimeError):
    pass


def _sign(params: dict, api_secret: str) -> str:
    to_sign = "&".join(f"{k}={params[k]}" for k in sorted(params))
    return hashlib.sha1((to_sign + api_secret).encode()).hexdigest()


def upload_images(paths: list[Path], cloud_name: str, api_key: str, api_secret: str,
                  folder: str = "card-news", http: httpx.Client | None = None) -> list[str]:
    http = http or httpx.Client(timeout=120)
    url = f"https://api.cloudinary.com/v1_1/{cloud_name}/image/upload"
    urls = []
    for p in paths:
        params = {"folder": folder, "timestamp": str(int(time.time()))}
        data = {**params, "api_key": api_key, "signature": _sign(params, api_secret)}
        with open(p, "rb") as f:
            r = http.post(url, data=data, files={"file": (p.name, f, "image/jpeg")})
        if r.status_code >= 400:
            raise HostingError(f"이미지 업로드 실패 ({p.name}): {r.text[:300]}")
        urls.append(r.json()["secure_url"])
    return urls
