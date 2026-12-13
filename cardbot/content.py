"""카드뉴스 원고: 직접 쓴 원고를 파싱하거나 Claude로 생성한다."""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field

MAX_SLIDES = 10          # 인스타 캐러셀은 20장까지 되지만 카드뉴스는 10장 이내가 읽기 좋다
CAPTION_LIMIT = 2200     # 인스타 캡션 최대 길이
HASHTAG_LIMIT = 30


@dataclass
class Slide:
    headline: str
    body: str = ""
    pos: str = "bottom"   # 사진 카드에서 글 위치 (top/bottom) — 얼굴·주요 피사체를 가리지 않게


@dataclass
class CardNews:
    title: str
    subtitle: str = ""
    slides: list[Slide] = field(default_factory=list)
    caption: str = ""
    hashtags: list[str] = field(default_factory=list)
    cover_pos: str = "bottom"

    def full_caption(self) -> str:
        tags = " ".join("#" + t.lstrip("#").replace(" ", "") for t in self.hashtags[:HASHTAG_LIMIT])
        text = self.caption.strip()
        return (f"{text}\n\n{tags}" if tags else text)[:CAPTION_LIMIT]

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "CardNews":
        return cls(
            title=d["title"],
            subtitle=d.get("subtitle", ""),
            slides=[Slide(**s) for s in d.get("slides", [])],
            caption=d.get("caption", ""),
            hashtags=list(d.get("hashtags", [])),
            cover_pos=d.get("cover_pos", "bottom"),
        )


class ContentError(ValueError):
    pass


MANUAL_HELP = """원고 형식 (구분선 --- 로 장을 나눕니다)

표지 제목
표지 부제 (선택)
---
2장 소제목
2장 본문
---
3장 소제목
3장 본문
---
캡션: 인스타 본문에 들어갈 글
태그: 카드뉴스, 정보, 꿀팁"""


def looks_manual(text: str) -> bool:
    return "\n---" in text or text.strip().startswith("---")


def parse_manual(text: str) -> CardNews:
    blocks = [b.strip() for b in text.replace("\r\n", "\n").split("\n---") if b.strip()]
    blocks = [b.lstrip("-").strip() for b in blocks]
    caption, hashtags, slide_blocks = "", [], []
    for b in blocks:
        lines = b.split("\n")
        meta = [ln for ln in lines if ln.startswith(("캡션:", "태그:"))]
        if meta:
            for i, ln in enumerate(lines):
                if ln.startswith("캡션:"):
                    rest = [x for x in lines[i + 1:] if not x.startswith("태그:")]
                    caption = "\n".join([ln[3:].strip(), *rest]).strip()
                elif ln.startswith("태그:"):
                    hashtags = [t.strip().lstrip("#") for t in ln[3:].replace("#", ",").split(",") if t.strip()]
            continue
        slide_blocks.append(lines)

    if not slide_blocks:
        raise ContentError("표지 제목이 없습니다.\n\n" + MANUAL_HELP)
    cover = slide_blocks[0]
    card = CardNews(title=cover[0].strip(), subtitle="\n".join(cover[1:]).strip(), caption=caption, hashtags=hashtags)
    for lines in slide_blocks[1:]:
        card.slides.append(Slide(headline=re.sub(r"^\d+[.)]\s*", "", lines[0].strip()), body="\n".join(lines[1:]).strip()))
    validate(card)
    return card


def validate(card: CardNews) -> None:
    if not card.title:
        raise ContentError("표지 제목이 비어 있습니다.")
    # 표지 + 본문 + 마지막 장(팔로우 안내) ≤ MAX_SLIDES
    if len(card.slides) + 2 > MAX_SLIDES:
        raise ContentError(f"본문은 최대 {MAX_SLIDES - 2}장까지 가능합니다 (지금 {len(card.slides)}장).")
    if len(card.slides) < 1:
        raise ContentError("본문 장이 최소 1장은 있어야 합니다 (인스타 캐러셀은 2장 이상).")


# ---------------- Claude 생성 ----------------

SYSTEM_PROMPT = """너는 한국어 인스타그램 카드뉴스 에디터다.
- 표지 제목은 18자 이내, 스크롤을 멈추게 하는 후킹 문장.
- 본문 장은 4~7장. 각 장 소제목 16자 이내, 본문 2~3줄(줄당 20자 안팎), 한 장에 하나의 메시지.
- 사실이 확실하지 않은 수치·날짜는 쓰지 말고, 주어진 자료에 있는 내용만 쓴다.
- 캡션은 3~6줄, 마지막 줄에 저장·공유를 권하는 한 문장. 해시태그는 5~10개, # 없이 단어만."""

SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "subtitle": {"type": "string"},
        "slides": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"headline": {"type": "string"}, "body": {"type": "string"}},
                "required": ["headline", "body"],
                "additionalProperties": False,
            },
        },
        "caption": {"type": "string"},
        "hashtags": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["title", "subtitle", "slides", "caption", "hashtags"],
    "additionalProperties": False,
}


def generate_with_claude(request: str, model: str, previous: CardNews | None = None) -> CardNews:
    """주제/자료(request)로 원고를 만든다. previous가 있으면 수정 요청으로 처리."""
    if previous is None:
        user = f"다음 주제/자료로 카드뉴스 원고를 만들어줘.\n\n{request}"
    else:
        user = (
            "아래 카드뉴스 원고를 수정 요청대로 고쳐줘. 요청하지 않은 부분은 그대로 둬.\n\n"
            f"[현재 원고]\n{json.dumps(previous.to_dict(), ensure_ascii=False, indent=2)}\n\n"
            f"[수정 요청]\n{request}"
        )
    try:
        card = CardNews.from_dict(claude_json(SYSTEM_PROMPT, user, SCHEMA, model))
    except (KeyError, TypeError) as e:
        raise ContentError(f"AI 응답을 읽지 못했습니다: {e}") from e
    card.slides = card.slides[: MAX_SLIDES - 2]
    validate(card)
    return card


def claude_json(system: str, user_content, schema: dict, model: str) -> dict:
    """Claude에 구조화 출력(JSON 스키마)으로 요청하고 dict를 돌려준다."""
    import anthropic

    client = anthropic.Anthropic()  # ANTHROPIC_API_KEY 또는 `ant auth login` 자격증명 사용
    response = client.beta.messages.create(
        model=model,
        max_tokens=16000,
        system=system,
        messages=[{"role": "user", "content": user_content}],
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": schema}},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",  # 안전 분류기가 거절하면 서버가 대체 모델로 재시도
    )
    if response.stop_reason == "refusal":
        raise ContentError("AI가 이 요청의 작성을 거절했습니다. 내용을 바꾸거나 직접 작성해 주세요.")
    if response.stop_reason == "max_tokens":
        raise ContentError("AI 응답이 너무 길어 잘렸습니다. 자료를 줄여서 다시 보내 주세요.")
    text = "".join(b.text for b in response.content if b.type == "text")
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        raise ContentError(f"AI 응답을 읽지 못했습니다: {e}") from e


def image_blocks(paths, max_images: int = 10, max_side: int = 1024) -> list[dict]:
    """이미지를 Claude 입력용 base64 블록으로 (긴 변 1024px로 줄여 비용 절약)."""
    import base64
    import io

    from PIL import Image

    blocks = []
    for p in list(paths)[:max_images]:
        img = Image.open(p).convert("RGB")
        img.thumbnail((max_side, max_side))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=85)
        blocks.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                   "data": base64.standard_b64encode(buf.getvalue()).decode()}})
    return blocks


def parse_caption(text: str) -> tuple[str, list[str]]:
    """'태그:' 줄을 해시태그로 떼어 낸 캡션."""
    lines, tags = [], []
    for ln in text.strip().split("\n"):
        if ln.startswith("태그:"):
            tags = [t.strip().lstrip("#") for t in ln[3:].replace("#", ",").split(",") if t.strip()]
        else:
            lines.append(ln[3:].strip() if ln.startswith("캡션:") else ln)
    return "\n".join(lines).strip(), tags


CAPTION_SYSTEM = """너는 디자인 스튜디오의 인스타그램 담당자다. 첨부된 카드뉴스/디자인 이미지를 보고 게시물 캡션을 쓴다.
- 이미지에 실제로 보이는 내용만 근거로 쓴다. 보이지 않는 수치·고객명·사실을 지어내지 않는다.
- title: 이 게시물을 한 줄로 요약한 제목(20자 이내).
- caption: 3~6줄. 첫 줄은 피드에서 '더 보기' 전에 보이는 후킹 문장. 마지막 줄은 저장·문의를 권하는 한 문장.
- hashtags: 5~12개, # 없이 단어만. 디자인 업종 태그와 주제 태그를 섞는다."""

CAPTION_SCHEMA = {
    "type": "object",
    "properties": {"title": {"type": "string"}, "caption": {"type": "string"},
                   "hashtags": {"type": "array", "items": {"type": "string"}}},
    "required": ["title", "caption", "hashtags"],
    "additionalProperties": False,
}


def caption_from_images(paths, note: str, model: str) -> CardNews:
    """업로드된 이미지(와 메모)로 제목·캡션·해시태그를 만든다."""
    content = image_blocks(paths) + [{"type": "text", "text": f"메모(있으면 반영): {note or '없음'}"}]
    d = claude_json(CAPTION_SYSTEM, content, CAPTION_SCHEMA, model)
    return CardNews(title=d["title"], caption=d["caption"], hashtags=d["hashtags"])


PHOTO_SYSTEM = """너는 디자인 스튜디오의 인스타그램 카드뉴스 에디터다. 첨부한 사진들로 사진 카드뉴스를 만든다.
- 사진 1장 = 카드 1장. 첫 사진은 표지, 나머지 사진은 순서대로 본문 장이 된다. slides 개수는 정확히 (사진 수 - 1)개.
- 사진에 실제로 보이는 것과 메모에 있는 내용만 쓴다. 보이지 않는 수치·장소명·고객명·사실을 지어내지 않는다.
- 표지 title 16자 이내 후킹 문장, subtitle 20자 이내(없으면 빈 문자열).
- 본문 장 headline 14자 이내, body 1~2줄(줄당 18자 안팎). 사진을 설명하되 사진을 보면 알 수 있는 말은 반복하지 않는다.
- cover_pos와 각 slide의 pos는 글을 놓을 위치(top 또는 bottom). 사람 얼굴이나 주요 피사체가 없는 쪽을 고른다.
- caption 3~6줄(첫 줄 후킹, 마지막 줄 저장·문의 권유), hashtags 5~12개(# 없이)."""


def photo_schema() -> dict:
    slide = {"type": "object",
             "properties": {"headline": {"type": "string"}, "body": {"type": "string"},
                            "pos": {"type": "string", "enum": ["top", "bottom"]}},
             "required": ["headline", "body", "pos"], "additionalProperties": False}
    return {"type": "object",
            "properties": {"title": {"type": "string"}, "subtitle": {"type": "string"},
                           "cover_pos": {"type": "string", "enum": ["top", "bottom"]},
                           "slides": {"type": "array", "items": slide},
                           "caption": {"type": "string"}, "hashtags": {"type": "array", "items": {"type": "string"}}},
            "required": ["title", "subtitle", "cover_pos", "slides", "caption", "hashtags"],
            "additionalProperties": False}


def card_from_photos(photos, note: str, model: str, previous: "CardNews | None" = None) -> CardNews:
    """사진(과 메모/수정 요청)으로 사진 카드뉴스 원고를 만든다."""
    n = len(photos)
    text = f"사진 수: {n}장 → 본문 장은 정확히 {max(n - 1, 1)}개.\n메모: {note or '없음'}"
    if previous is not None:
        text += f"\n\n[현재 원고]\n{json.dumps(previous.to_dict(), ensure_ascii=False)}\n위 원고를 메모의 요청대로 고쳐줘."
    d = claude_json(PHOTO_SYSTEM, image_blocks(photos, max_images=20) + [{"type": "text", "text": text}],
                    photo_schema(), model)
    card = CardNews.from_dict(d)
    card.slides = card.slides[: max(n - 1, 1)]
    return card
