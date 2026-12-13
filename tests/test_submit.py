"""Claude Code → 텔레그램 승인 대기 (submit) — 네트워크 없음."""
import json

import pytest
from PIL import Image

from cardbot import content as C
from cardbot import submit as S


def _photos(tmp_path, n):
    out = []
    for i in range(n):
        p = tmp_path / f"p{i}.jpg"
        Image.new("RGB", (1200, 900), (40 * i, 80, 120)).save(p)
        out.append(p)
    return out


def _card(tmp_path, slides=2, **extra):
    d = {"title": "표지", "subtitle": "부제", "cover_pos": "middle",
         "slides": [{"headline": f"{i}장", "body": "설명", "pos": "top"} for i in range(slides)],
         "caption": "캡션", "hashtags": ["디자인"], **extra}
    p = tmp_path / "card.json"
    p.write_text(json.dumps(d, ensure_ascii=False))
    return p


def test_load_and_check(tmp_path):
    card = S.load_card(_card(tmp_path))
    assert card.cover_pos == "bottom" and card.slides[0].pos == "top"
    assert S.check(card, _photos(tmp_path, 3)) == []
    assert any("사진 2장" in w for w in S.check(card, _photos(tmp_path, 2)))
    with pytest.raises(C.ContentError):
        S.check(C.CardNews(title="", slides=[C.Slide("a", "b")]), [])
    (tmp_path / "bad.json").write_text("{")
    with pytest.raises(C.ContentError):
        S.load_card(tmp_path / "bad.json")


def test_submit_creates_photo_draft_and_sends(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "1:x")
    monkeypatch.setenv("TELEGRAM_ALLOWED_USER_IDS", "42")
    sent = []

    async def fake_send(bot, draft):
        sent.append(draft)
    monkeypatch.setattr(S, "_send", fake_send)
    assert S.main([str(_card(tmp_path)), *map(str, _photos(tmp_path, 3))]) == 0
    from cardbot.storage import DraftStore
    d = sent[0]
    store = DraftStore(tmp_path / "data")
    assert d.kind == "photo" and len(store.photos(d.id)) == 3
    assert store.get(d.id).card.title == "표지"


def test_preview_only_does_not_send(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(S, "_send", lambda *a: (_ for _ in ()).throw(AssertionError("sent")))
    assert S.main([str(_card(tmp_path)), *map(str, _photos(tmp_path, 3)), "--preview"]) == 0
    imgs = list((tmp_path / "data" / "preview").glob("*/*.jpg"))
    assert len(imgs) == 4
