"""네트워크 없이 도는 테스트: 원고 파싱, 인스타 발행 순서, 이미지 업로드 서명."""
import hashlib
import json
from pathlib import Path
from urllib.parse import parse_qs

import httpx
import pytest

from cardbot.content import ContentError, parse_manual
from cardbot.hosting import upload_images
from cardbot.instagram import InstagramClient, InstagramError, TokenStore

ROOT = Path(__file__).resolve().parent.parent


def test_parse_sample():
    card = parse_manual((ROOT / "sample.txt").read_text())
    assert card.title == "월급날 꼭 해야 할"
    assert len(card.slides) == 5
    assert card.slides[0].headline == "통장 쪼개기"  # 앞 번호 제거
    assert card.caption.startswith("월급은")
    assert card.full_caption().endswith("#가계부")


def test_parse_requires_body_slide():
    with pytest.raises(ContentError):
        parse_manual("표지만 있음\n---\n캡션: 글")


def _fake_ig(log, fail_status=None):
    counter = {"n": 0}

    def handler(req: httpx.Request):
        path = req.url.path
        params = dict(req.url.params) if req.method == "GET" else {k: v[0] for k, v in parse_qs(req.content.decode()).items()}
        log.append((req.method, path, params))
        if path.endswith("/me"):
            return httpx.Response(200, json={"data": [{"user_id": "17841", "username": "tester"}]})
        if path.endswith("/media"):
            counter["n"] += 1
            return httpx.Response(200, json={"id": f"c{counter['n']}"})
        if path.endswith("/media_publish"):
            return httpx.Response(200, json={"id": "post1"})
        if params.get("fields") == "status_code":
            return httpx.Response(200, json={"status_code": fail_status or "FINISHED"})
        if params.get("fields") == "permalink":
            return httpx.Response(200, json={"permalink": "https://www.instagram.com/p/xyz/"})
        if path.endswith("/refresh_access_token"):
            return httpx.Response(200, json={"access_token": "NEW", "expires_in": 5184000})
        return httpx.Response(400, json={"error": {"message": "unexpected", "code": 100}})

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_publish_carousel_order(tmp_path):
    log = []
    ig = InstagramClient(TokenStore(tmp_path / "t.json", "TOKEN"), http=_fake_ig(log), poll_interval=0)
    media_id = ig.publish_carousel(["https://x/1.jpg", "https://x/2.jpg", "https://x/3.jpg"], "캡션")
    assert media_id == "post1"
    posts = [(p, prm) for m, p, prm in log if m == "POST"]
    # 자식 3개 → 캐러셀 → 발행
    assert [prm.get("is_carousel_item") for _, prm in posts[:3]] == ["true"] * 3
    assert posts[3][1]["media_type"] == "CAROUSEL" and posts[3][1]["children"] == "c1,c2,c3"
    assert posts[3][1]["caption"] == "캡션"
    assert posts[4][0].endswith("/17841/media_publish") and posts[4][1]["creation_id"] == "c4"
    assert all(prm["access_token"] == "TOKEN" for _, _, prm in log)
    assert ig.permalink("post1").startswith("https://www.instagram.com/p/")


def test_publish_error_status(tmp_path):
    ig = InstagramClient(TokenStore(tmp_path / "t.json", "TOKEN"), user_id="1", http=_fake_ig([], "ERROR"), poll_interval=0)
    with pytest.raises(InstagramError):
        ig.publish_carousel(["https://x/1.jpg", "https://x/2.jpg"], "c")


def test_refresh_saves_token(tmp_path):
    store = TokenStore(tmp_path / "t.json", "OLD")
    ig = InstagramClient(store, user_id="1", http=_fake_ig([]))
    ig.refresh_token()
    assert store.token == "NEW"
    assert json.loads((tmp_path / "t.json").read_text())["expires_in"] == 5184000


def test_cloudinary_signature(tmp_path):
    img = tmp_path / "01.jpg"
    img.write_bytes(b"\xff\xd8fake")
    seen = {}

    def handler(req):
        body = req.content.decode("latin-1")
        seen["body"] = body
        return httpx.Response(200, json={"secure_url": "https://res.cloudinary.com/demo/01.jpg"})

    urls = upload_images([img], "demo", "KEY", "SECRET", http=httpx.Client(transport=httpx.MockTransport(handler)))
    assert urls == ["https://res.cloudinary.com/demo/01.jpg"]
    import re
    ts = re.search(r'name="timestamp"\r\n\r\n(\d+)', seen["body"]).group(1)
    expected = hashlib.sha1(f"folder=card-news&timestamp={ts}SECRET".encode()).hexdigest()
    assert expected in seen["body"]


def test_bot_builds(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    from cardbot.bot import CardBot
    from cardbot.config import Settings
    s = Settings()
    s.telegram_token, s.allowed_user_ids = "123:ABC", {1}
    app = CardBot(s).build()
    assert len(app.handlers[0]) == 6


def test_single_image_publish(tmp_path):
    log = []
    ig = InstagramClient(TokenStore(tmp_path / "t.json", "TOKEN"), user_id="9", http=_fake_ig(log), poll_interval=0)
    assert ig.publish(["https://x/1.jpg"], "c") == "post1"
    posts = [prm for m, _, prm in log if m == "POST"]
    assert "is_carousel_item" not in posts[0] and posts[0]["caption"] == "c"


def test_new_env_token_beats_old_refreshed_token(tmp_path):
    TokenStore(tmp_path / "t.json", "OLD").save("REFRESHED", 100)
    assert TokenStore(tmp_path / "t.json", "OLD").token == "REFRESHED"   # 같은 .env 토큰 → 연장본 사용
    assert TokenStore(tmp_path / "t.json", "NEW").token == "NEW"         # .env에 새 토큰 → 새 토큰 사용
