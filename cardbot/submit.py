"""Claude Code(구독)로 만든 카드뉴스를 텔레그램 승인 대기로 보내기 — API 키 없이 쓰는 방법.

  python -m cardbot submit 원고.json 사진1.jpg 사진2.jpg ...   → 텔레그램으로 미리보기 + 승인 버튼 전송
  python -m cardbot submit 원고.json 사진... --preview         → 보내지 않고 카드 이미지만 만들어 경로 출력

원고는 JSON(아래) 또는 --- 로 나눈 텍스트 원고(MANUAL_HELP 형식).
  {"title": "표지 제목", "subtitle": "표지 부제", "cover_pos": "bottom",
   "slides": [{"headline": "2장 제목", "body": "2장 설명", "pos": "bottom"}, ...],
   "caption": "인스타 캡션", "hashtags": ["태그1", "태그2"]}
사진이 있으면 1번 사진 = 표지, 2번 사진 = slides[0] … (사진 카드). 없으면 기본 디자인 카드.
승인·게시는 실행 중인 봇(python -m cardbot)이 처리한다.
"""
from __future__ import annotations

import asyncio
import json
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

from . import content as C
from .config import Settings
from .images import prepare_photos
from .render import render_cards

MAX_PHOTOS = 19  # 표지 + 본문 18장 + 마지막 안내 장 = 20 (캐러셀 최대)


def load_card(path: Path) -> C.CardNews:
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        try:
            card = C.CardNews.from_dict(json.loads(text))
        except (json.JSONDecodeError, KeyError, TypeError) as e:
            raise C.ContentError(f"원고 JSON 형식 오류: {e}")
    else:
        card = C.parse_manual(text)
    for s in card.slides:
        if s.pos not in ("top", "bottom"):
            s.pos = "bottom"
    if card.cover_pos not in ("top", "bottom"):
        card.cover_pos = "bottom"
    return card


def check(card: C.CardNews, photos: list[Path]) -> list[str]:
    """문제가 있으면 ContentError, 주의할 점은 경고 목록으로."""
    if not card.title:
        raise C.ContentError("표지 제목(title)이 비어 있습니다.")
    if not card.slides:
        raise C.ContentError("본문(slides)이 최소 1장 있어야 합니다.")
    warnings = []
    if photos:
        if len(photos) > MAX_PHOTOS:
            raise C.ContentError(f"사진은 최대 {MAX_PHOTOS}장입니다 (지금 {len(photos)}장).")
        if len(card.slides) + 2 > 20:
            raise C.ContentError("표지 + 본문 + 마지막 장이 20장을 넘습니다.")
        if len(card.slides) != len(photos) - 1:
            warnings.append(f"사진 {len(photos)}장, 본문 {len(card.slides)}장 — 보통 본문 = 사진 수 - 1 "
                            "(사진이 없는 본문 장은 기본 디자인, 남는 사진은 쓰이지 않음)")
    else:
        C.validate(card)
    if not card.caption:
        warnings.append("캡션(caption)이 비어 있습니다.")
    return warnings


async def _send(bot_obj, draft) -> None:
    from telegram import Bot

    async with Bot(bot_obj.s.telegram_token) as tg:
        ctx = SimpleNamespace(bot=tg, user_data={})
        for uid in sorted(bot_obj.s.allowed_user_ids):
            await tg.send_message(uid, "🤖 Claude가 만든 카드뉴스가 도착했습니다. 확인 후 승인해 주세요.")
            await bot_obj._send_preview(uid, draft, ctx)


def main(args: list[str]) -> int:
    preview = "--preview" in args
    args = [a for a in args if a != "--preview"]
    if not args:
        print(__doc__)
        return 1
    card_path, photos = Path(args[0]), [Path(p) for p in args[1:]]
    for p in [card_path, *photos]:
        if not p.exists():
            print(f"❌ 파일이 없습니다: {p}")
            return 1
    s = Settings()
    try:
        card = load_card(card_path)
        for w in check(card, photos):
            print(f"⚠️ {w}")
    except C.ContentError as e:
        print(f"❌ {e}")
        return 1

    if preview:
        from datetime import datetime
        out = s.data_dir / "preview" / datetime.now().strftime("%m%d-%H%M%S")
        out.mkdir(parents=True, exist_ok=True)
        prepared = prepare_photos(photos, out / "photos") if photos else None
        files = render_cards(card, out, s.brand_name, s.brand_handle, s.brand_color, prepared)
        print("미리보기 (텔레그램으로 보내지 않음):")
        for f in files:
            print(f"  {f}")
        return 0

    if not s.telegram_token or not s.allowed_user_ids:
        print("❌ 텔레그램 봇 토큰과 승인자 ID가 필요합니다 (설정가이드 1·2단계).")
        return 1
    from .bot import CardBot

    bot = CardBot(s)
    kind = "photo" if photos else "template"
    draft = bot.store.new(card, source=f"Claude Code 작성 ({card_path.name})", kind=kind)
    if photos:
        prepare_photos(photos, bot.store.dir(draft.id) / "photos")
    shutil.copy(card_path, bot.store.dir(draft.id) / f"claude_{card_path.name}")
    try:
        asyncio.run(_send(bot, draft))
    except Exception as e:
        print(f"❌ 텔레그램 전송 실패: {e}")
        return 1
    print(f"✅ 텔레그램으로 보냈습니다 (초안 {draft.id}, 카드 {len(bot.store.images(draft.id))}장).")
    print("   텔레그램에서 [✅ 게시]를 누르면 올라갑니다. 봇(python -m cardbot)이 실행 중이어야 버튼이 동작합니다.")
    if s.dry_run:
        print("   🧪 지금은 테스트 모드(DRY_RUN=true)라 승인해도 실제로 올라가지 않습니다.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
