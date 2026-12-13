"""사진 → 카드뉴스 만들기 흐름 (실제 렌더링 포함, 네트워크·AI 없음)."""
import asyncio
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

from cardbot.content import CardNews


class Msg:
    chat_id = 1

    def __init__(self, sent):
        self.sent = sent

    async def reply_text(self, text, **kw):
        self.sent.append(text)
        return SimpleNamespace(edit_text=self._noop, delete=self._noop)

    async def _noop(self, *a, **k):
        pass


class Bot:
    def __init__(self, sent):
        self.sent = sent

    async def send_message(self, chat_id, text, **kw):
        self.sent.append(text)

    async def send_media_group(self, chat_id, media):
        self.sent.append(f"album:{len(media)}")

    async def send_photo(self, chat_id, photo):
        self.sent.append("photo")


def _setup(tmp_path, monkeypatch, caption):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    from cardbot.bot import CardBot
    from cardbot.config import Settings
    s = Settings()
    s.anthropic_enabled = False
    b = CardBot(s)
    d = b.store.new(CardNews(title="x", caption=caption), source=caption, kind="images")
    src = b.store.dir(d.id) / "src"
    src.mkdir(parents=True)
    colors = [(220, 40, 40), (40, 200, 40), (40, 40, 220)]
    for i, c in enumerate(colors, start=1):
        Image.new("RGB", (1600, 900), c).save(src / f"{i:02d}.jpg")   # 가로 사진도 4:5로 꽉 채워져야 함
    return b, d


def test_cardify_with_manual_script(tmp_path, monkeypatch):
    script = "현장 스케치\n12월 작업 기록\n---\n로고 작업\n심볼을 다듬었습니다\n---\n패키지\n색을 정리했습니다\n---\n캡션: 작업 기록입니다\n태그: 브랜딩"
    b, d = _setup(tmp_path, monkeypatch, script)
    sent = []
    q = SimpleNamespace(data="cardify:x", message=Msg(sent))

    async def no_markup(*a, **k):
        pass
    q.edit_message_reply_markup = no_markup
    asyncio.run(b._cardify(q, d, SimpleNamespace(bot=Bot(sent), user_data={})))

    new = [x for x in b.store.root.iterdir() if x.name != d.id]
    assert len(new) == 1
    nd = b.store.get(new[0].name)
    assert nd.kind == "photo" and nd.card.title == "현장 스케치" and len(nd.card.slides) == 2
    cards = b.store.images(nd.id)
    assert len(cards) == 4 and Image.open(cards[0]).size == (1080, 1350)
    # 표지 위쪽 = 1번 사진(빨강)이 꽉 차 있어야 함, 2장 = 초록 사진
    r, g, _ = Image.open(cards[0]).getpixel((540, 200))
    assert r > 150 and g < 90
    assert Image.open(cards[1]).getpixel((540, 200))[1] > 150
    assert b.store.get(d.id).status == "cancelled"
    assert "album:4" in sent


def test_cardify_without_ai_or_script_asks_for_script(tmp_path, monkeypatch):
    b, d = _setup(tmp_path, monkeypatch, "그냥 캡션")
    sent, user_data = [], {}
    q = SimpleNamespace(data="cardify:x", message=Msg(sent))

    async def no_markup(*a, **k):
        pass
    q.edit_message_reply_markup = no_markup
    asyncio.run(b._cardify(q, d, SimpleNamespace(bot=Bot(sent), user_data=user_data)))
    assert user_data.get("cardify") == d.id
    assert b.store.get(d.id).status == "pending"
    assert any("원고를 보내 주시면" in t for t in sent)
