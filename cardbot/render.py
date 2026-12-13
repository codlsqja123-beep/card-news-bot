"""원고 → 1080×1350 JPEG 카드 (HTML 템플릿을 Playwright로 캡처)."""
from __future__ import annotations

import io
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

from .content import CardNews

TEMPLATE = Path(__file__).resolve().parent / "templates" / "card.html"
WIDTH, HEIGHT = 1080, 1350  # 4:5 — 인스타 피드에서 가장 크게 보이는 비율


def slide_payloads(card: CardNews, brand_name: str, handle: str, color: str,
                   photos: list[Path] | None = None) -> list[dict]:
    """photos가 있으면 표지=1번 사진, 본문 n장=n+1번 사진을 배경으로 쓴다 (사진이 모자라면 기본 카드)."""
    photos = photos or []
    uri = lambda i: photos[i].resolve().as_uri() if i < len(photos) else ""
    total = len(card.slides) + 2
    common = {"brandName": brand_name, "handle": handle, "brandColor": color, "total": total}
    items = [{**common, "kind": "cover", "index": 1, "title": card.title, "subtitle": card.subtitle,
              "photo": uri(0), "pos": card.cover_pos}]
    for i, s in enumerate(card.slides, start=1):
        items.append({**common, "kind": "slide", "index": i + 1, "number": i, "headline": s.headline, "body": s.body,
                      "photo": uri(i), "pos": s.pos})
    items.append({**common, "kind": "outro", "index": total})
    return items


def render_cards(card: CardNews, out_dir: Path, brand_name: str, handle: str, color: str,
                 photos: list[Path] | None = None) -> list[Path]:
    """카드 이미지를 out_dir에 01.jpg, 02.jpg ... 로 저장하고 경로 목록을 돌려준다."""
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.jpg"):
        old.unlink()
    paths: list[Path] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--force-color-profile=srgb"])
        try:
            page = browser.new_page(viewport={"width": WIDTH, "height": HEIGHT}, device_scale_factor=1)
            page.goto(TEMPLATE.as_uri(), wait_until="networkidle")
            for n, payload in enumerate(slide_payloads(card, brand_name, handle, color, photos), start=1):
                page.evaluate("d => window.renderCard(d)", payload)
                png = page.screenshot(clip={"x": 0, "y": 0, "width": WIDTH, "height": HEIGHT})
                path = out_dir / f"{n:02d}.jpg"
                # 인스타 API는 JPEG만 받는다 (sRGB, 8MB 이하)
                Image.open(io.BytesIO(png)).convert("RGB").save(path, "JPEG", quality=92, optimize=True)
                paths.append(path)
        finally:
            browser.close()
    return paths
