"""네이버 블로그 원고 (반자동).

네이버는 글쓰기 API가 없어서(2020년 종료) 봇이 직접 게시하지 않는다.
제목·본문·태그·이미지 순서를 완성해 텔레그램으로 보내면, 사람이 스마트에디터에
붙여 넣고 [📷 사진 N] 자리에 같은 번호 이미지를 넣어 발행한다.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .content import CardNews, claude_json, image_blocks


@dataclass
class BlogSection:
    heading: str = ""
    text: str = ""
    image: int = 0        # 1부터. 0이면 사진 없음


@dataclass
class BlogPost:
    title: str
    intro: str = ""
    sections: list[BlogSection] = field(default_factory=list)
    outro: str = ""
    tags: list[str] = field(default_factory=list)

    def body_text(self) -> str:
        """스마트에디터에 그대로 붙여 넣을 본문."""
        parts = [self.intro.strip()] if self.intro.strip() else []
        for s in self.sections:
            if s.image:
                parts.append(f"[📷 사진 {s.image}]")
            if s.heading:
                parts.append(f"■ {s.heading}")
            if s.text.strip():
                parts.append(s.text.strip())
        if self.outro.strip():
            parts.append(self.outro.strip())
        return "\n\n".join(parts)

    def tags_text(self) -> str:
        return ", ".join(t.lstrip("#") for t in self.tags[:30])

    def save(self, folder: Path) -> Path:
        path = folder / "blog.txt"
        path.write_text(f"[제목]\n{self.title}\n\n[본문]\n{self.body_text()}\n\n[태그]\n{self.tags_text()}\n")
        (folder / "blog.json").write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2))
        return path


def from_card(card: CardNews, image_count: int, brand_name: str) -> BlogPost:
    """AI 없이 카드 원고를 블로그 글로 옮긴다."""
    title = f"{card.title} {card.subtitle}".strip().replace("\n", " ")
    post = BlogPost(title=title, intro=card.caption, tags=card.hashtags)
    if card.slides:  # 템플릿 카드: 표지 → 장마다 사진+설명
        post.sections.append(BlogSection(image=1))
        for i, s in enumerate(card.slides, start=2):
            post.sections.append(BlogSection(heading=s.headline, text=s.body, image=i if i <= image_count else 0))
    else:            # 업로드 이미지: 사진을 순서대로
        post.sections = [BlogSection(image=i) for i in range(1, image_count + 1)]
    post.outro = f"{brand_name}이었습니다. 도움이 되셨다면 공감과 이웃 추가 부탁드려요." if brand_name else ""
    return post


BLOG_SYSTEM = """너는 디자인 스튜디오의 네이버 블로그 에디터다. 인스타그램 카드뉴스를 네이버 블로그 글로 옮긴다.
- 첨부 이미지와 카드 원고에 있는 내용만 근거로 쓴다. 없는 수치·고객사·사실을 지어내지 않는다.
- title: 검색될 핵심 키워드를 앞쪽에 넣은 30자 안팎의 제목.
- intro: 2~4문장, 이 글을 읽으면 무엇을 얻는지.
- sections: 이미지 순서대로 구성. image는 1부터 시작하는 사진 번호(모든 사진을 한 번씩 쓴다). heading은 짧은 소제목, text는 2~5문장의 설명.
- outro: 2~3문장 마무리 + 문의·이웃추가 권유.
- 전체 본문 1,500~2,500자, 구어체 존댓말, 문단은 짧게.
- tags: 8~15개, # 없이."""

BLOG_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "intro": {"type": "string"},
        "sections": {"type": "array", "items": {
            "type": "object",
            "properties": {"heading": {"type": "string"}, "text": {"type": "string"}, "image": {"type": "integer"}},
            "required": ["heading", "text", "image"], "additionalProperties": False}},
        "outro": {"type": "string"},
        "tags": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["title", "intro", "sections", "outro", "tags"],
    "additionalProperties": False,
}


def with_claude(card: CardNews, images: list[Path], brand_name: str, model: str) -> BlogPost:
    text = (f"브랜드: {brand_name}\n사진 수: {len(images)}장\n\n[카드뉴스 원고]\n"
            f"{json.dumps(card.to_dict(), ensure_ascii=False, indent=2)}")
    d = claude_json(BLOG_SYSTEM, image_blocks(images, max_images=20) + [{"type": "text", "text": text}], BLOG_SCHEMA, model)
    post = BlogPost(title=d["title"], intro=d["intro"], outro=d["outro"], tags=d["tags"],
                    sections=[BlogSection(**s) for s in d["sections"]])
    for s in post.sections:  # 범위를 벗어난 사진 번호는 버린다
        if not 0 <= s.image <= len(images):
            s.image = 0
    return post
