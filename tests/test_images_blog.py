"""이미지 규격 맞추기, 블로그 원고, 앨범 → 초안 흐름 (네트워크 없음)."""
import asyncio
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

from cardbot import blog as B
from cardbot.content import CardNews, Slide, parse_manual
from cardbot.images import normalize_images

ROOT = Path(__file__).resolve().parent.parent


def _img(path, size, color=(255, 255, 255), fmt="PNG"):
    Image.new("RGBA" if fmt == "PNG" else "RGB", size, color).save(path, fmt)
    return path


def test_normalize_tall_and_mixed(tmp_path):
    src = [_img(tmp_path / "a.png", (1080, 1920)),          # 9:16 → 4:5로 좌우 여백
           _img(tmp_path / "b.png", (2000, 2000), (10, 10, 10))]  # 정사각 → 첫 장 비율(4:5)로
    out = normalize_images(src, tmp_path / "out")
    sizes = [Image.open(p).size for p in out]
    for w, h in sizes:
        assert abs(w / h - 0.8) < 0.01 and w <= 1440
    assert all(Image.open(p).format == "JPEG" and Image.open(p).mode == "RGB" for p in out)
    # 어두운 이미지는 어두운 여백
    assert Image.open(out[1]).getpixel((0, 0))[0] < 40


def test_normalize_keeps_allowed_ratio(tmp_path):
    out = normalize_images([_img(tmp_path / "a.jpg", (1080, 1080), fmt="JPEG")], tmp_path / "o")
    assert Image.open(out[0]).size == (1080, 1080)


def test_blog_from_template_card(tmp_path):
    card = parse_manual((ROOT / "sample.txt").read_text())
    post = B.from_card(card, image_count=7, brand_name="머니노트")
    body = post.body_text()
    assert post.title.startswith("월급날 꼭 해야 할")
    assert body.index("[📷 사진 1]") < body.index("■ 통장 쪼개기") < body.index("[📷 사진 3]")
    assert "[📷 사진 6]" in body and "[📷 사진 7]" not in body  # 마지막 안내 장은 블로그에서 뺌
    assert "가계부" in post.tags_text()
    txt = post.save(tmp_path)
    assert "[제목]" in txt.read_text() and (tmp_path / "blog.json").exists()


def test_blog_from_uploaded_images():
    card = CardNews(title="브랜딩 작업", caption="카페 리브랜딩 작업을 소개합니다.", hashtags=["브랜딩"])
    body = B.from_card(card, image_count=3, brand_name="").body_text()
    assert body.startswith("카페 리브랜딩") and body.count("[📷 사진") == 3


class FakeFile:
    def __init__(self, src):
        self.src, self.file_path = src, "photos/x.png"

    async def download_to_drive(self, path):
        Path(path).write_bytes(Path(self.src).read_bytes())


class FakeBot:
    def __init__(self, files):
        self.files, self.sent = files, []

    async def get_file(self, file_id):
        return FakeFile(self.files[file_id])

    async def send_message(self, chat_id, text, **kw):
        self.sent.append(text)
        return SimpleNamespace(edit_text=self._noop, delete=self._noop)

    async def _noop(self, *a, **k):
        pass


def test_album_becomes_image_draft(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    from cardbot.bot import CardBot
    from cardbot.config import Settings
    s = Settings()
    s.anthropic_enabled = False
    bot = CardBot(s)
    files = {f"f{i}": _img(tmp_path / f"{i}.png", (1080, 1350), (200, 30 * i, 30)) for i in range(3)}
    # 도착 순서가 섞여도 메시지 번호 순으로 정렬돼야 한다
    bot.albums[7] = {"items": [(12, "f2"), (10, "f0"), (11, "f1")], "chat_id": 1,
                     "caption": "카페 리브랜딩 작업\n로고부터 패키지까지\n태그: 브랜딩, 로고디자인"}
    fake = FakeBot(files)
    ctx = SimpleNamespace(job=SimpleNamespace(user_id=7, chat_id=1), bot=fake)
    asyncio.run(bot._finish_album(ctx))
    drafts = list((tmp_path / "data" / "drafts").iterdir())
    assert len(drafts) == 1
    d = bot.store.get(drafts[0].name)
    assert d.kind == "images" and d.card.hashtags == ["브랜딩", "로고디자인"]
    assert d.card.title == "카페 리브랜딩 작업"
    imgs = bot.store.images(d.id)
    assert [p.name for p in imgs] == ["01.jpg", "02.jpg", "03.jpg"]
    assert Image.open(imgs[0]).getpixel((500, 600))[1] < 15      # 첫 장 = f0 (초록 0)
    assert any("이미지 3장" in t for t in fake.sent)
