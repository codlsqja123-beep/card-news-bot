"""스레드 게시 + 인스타·스레드 동시 게시(부분 실패 → 재시도) 테스트. 네트워크 없음."""
import asyncio
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs

import httpx
import pytest

from cardbot.content import CardNews
from cardbot.instagram import InstagramError, TokenStore
from cardbot.threads import ThreadsClient, ThreadsError, fit_text, text_length, topic_tag


def _fake_threads(log, status="FINISHED"):
    n = {"c": 0}

    def handler(req):
        path = req.url.path
        assert req.url.host == "graph.threads.com"
        params = dict(req.url.params) if req.method == "GET" else {k: v[0] for k, v in parse_qs(req.content.decode()).items()}
        log.append((req.method, path, params))
        if path.endswith("/me"):
            return httpx.Response(200, json={"id": "555", "username": "studio"})
        if path.endswith("/threads"):
            n["c"] += 1
            return httpx.Response(200, json={"id": f"t{n['c']}"})
        if path.endswith("/threads_publish"):
            return httpx.Response(200, json={"id": "tpost"})
        if params.get("fields", "").startswith("status"):
            return httpx.Response(200, json={"status": status, "error_message": "UNKNOWN"})
        if params.get("fields") == "permalink":
            return httpx.Response(200, json={"permalink": "https://www.threads.com/@studio/post/abc"})
        if path.endswith("/refresh_access_token"):
            assert params["grant_type"] == "th_refresh_token"
            return httpx.Response(200, json={"access_token": "NEWTH", "expires_in": 5184000})
        return httpx.Response(400, json={"error": {"message": "unexpected"}})

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_text_limit_and_tag():
    assert text_length("가나다") == 3 and text_length("😀") == 4
    long = "가" * 600
    assert text_length(fit_text(long)) <= 500 and fit_text(long).endswith("…")
    assert fit_text("짧은 글") == "짧은 글"
    assert topic_tag(["#브랜딩.디자인", "로고"]) == "브랜딩디자인"
    assert topic_tag([]) == ""


def test_threads_carousel(tmp_path):
    log = []
    th = ThreadsClient(TokenStore(tmp_path / "t.json", "TT"), http=_fake_threads(log), poll_interval=0)
    assert th.publish(["https://x/1.jpg", "https://x/2.jpg"], "카페 리브랜딩", ["브랜딩", "로고"]) == "tpost"
    posts = [prm for m, _, prm in log if m == "POST"]
    assert [p["media_type"] for p in posts[:2]] == ["IMAGE", "IMAGE"] and posts[0]["is_carousel_item"] == "true"
    assert posts[2]["media_type"] == "CAROUSEL" and posts[2]["children"] == "t1,t2"
    assert posts[2]["text"] == "카페 리브랜딩" and posts[2]["topic_tag"] == "브랜딩"
    assert posts[3]["creation_id"] == "t3"
    assert any(p.endswith("/555/threads_publish") for m, p, _ in log if m == "POST")
    assert th.permalink("tpost").startswith("https://www.threads.com/")


def test_threads_single_and_error(tmp_path):
    log = []
    th = ThreadsClient(TokenStore(tmp_path / "t.json", "TT"), user_id="1", http=_fake_threads(log), poll_interval=0)
    th.publish(["https://x/1.jpg"], "", [])
    first = [prm for m, _, prm in log if m == "POST"][0]
    assert first["media_type"] == "IMAGE" and "text" not in first and "is_carousel_item" not in first
    bad = ThreadsClient(TokenStore(tmp_path / "b.json", "TT"), user_id="1", http=_fake_threads([], "ERROR"), poll_interval=0)
    with pytest.raises(ThreadsError, match="UNKNOWN"):
        bad.publish(["https://x/1.jpg"], "a")


def test_threads_refresh(tmp_path):
    store = TokenStore(tmp_path / "t.json", "OLD")
    ThreadsClient(store, user_id="1", http=_fake_threads([])).refresh_token()
    assert store.token == "NEWTH"


class FakeQuery:
    def __init__(self):
        self.texts = []

    async def edit_message_text(self, text, reply_markup=None):
        self.texts.append((text, reply_markup))


def test_partial_failure_then_retry(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    from cardbot import bot as botmod
    from cardbot.config import Settings
    s = Settings()
    s.ig_access_token, s.threads_access_token, s.dry_run = "IG", "TH", False  # .env 설정과 무관하게
    b = botmod.CardBot(s)
    uploads = []
    monkeypatch.setattr(botmod, "upload_images", lambda *a, **k: uploads.append(1) or ["https://x/1.jpg", "https://x/2.jpg"])
    calls = {"ig": 0, "th": 0}

    def ig_publish(urls, caption):
        calls["ig"] += 1
        return "igpost"

    def th_publish(urls, text, tags):
        calls["th"] += 1
        if calls["th"] == 1:
            raise ThreadsError("일시 오류")
        return "thpost"

    b.ig.publish, b.ig.permalink = ig_publish, lambda m: "https://instagram.com/p/1"
    b.threads.publish, b.threads.permalink = th_publish, lambda m: "https://threads.com/p/1"
    draft = b.store.new(CardNews(title="t", caption="c", hashtags=["a"]), source="", kind="images")

    q = FakeQuery()
    assert asyncio.run(b._publish(q, draft)) is False
    d = b.store.get(draft.id)
    assert d.status == "pending" and list(d.posted) == ["instagram"] and "스레드" in d.error
    # 재시도 버튼은 스레드만
    assert "스레드 게시" in q.texts[-1][1].inline_keyboard[0][0].text and "인스타" not in q.texts[-1][1].inline_keyboard[0][0].text

    assert asyncio.run(b._publish(q, d)) is True
    d = b.store.get(draft.id)
    assert d.status == "published" and set(d.posted) == {"instagram", "threads"}
    assert calls == {"ig": 1, "th": 2} and len(uploads) == 1   # 인스타 중복 게시 없음, 이미지는 한 번만 업로드
    assert "🎉" in q.texts[-1][0]


def test_dry_run_posts_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    from cardbot import bot as botmod
    from cardbot.config import Settings
    s = Settings()
    s.dry_run, s.telegram_token, s.allowed_user_ids = True, "1:A", {1}
    s.ig_access_token = s.threads_access_token = ""
    assert s.missing() == []
    b = botmod.CardBot(s)
    monkeypatch.setattr(botmod, "upload_images", lambda *a, **k: pytest.fail("업로드하면 안 됨"))
    b.ig.publish = b.threads.publish = lambda *a, **k: pytest.fail("게시하면 안 됨")
    draft = b.store.new(CardNews(title="t", caption="안녕", hashtags=["브랜딩", "로고"]), source="", kind="images")
    q = FakeQuery()
    assert asyncio.run(b._publish(q, draft)) is True
    text = q.texts[-1][0]
    assert "테스트 모드" in text and "#브랜딩 #로고" in text and "주제 태그: 브랜딩" in text
    assert b.store.get(draft.id).posted == {}
