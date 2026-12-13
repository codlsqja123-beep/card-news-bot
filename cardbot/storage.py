"""초안 저장소: data/drafts/<id>/draft.json + 카드 이미지."""
from __future__ import annotations

import json
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .content import CardNews

# 상태: pending(검토 대기) → publishing → published / failed, 또는 cancelled


@dataclass
class Draft:
    id: str
    card: CardNews
    source: str = ""          # 사용자가 보낸 원문(주제 또는 원고)
    kind: str = "template"    # template: 글로 카드 생성 / images: 업로드한 이미지 그대로 / photo: 사진 위에 글을 얹은 카드
    status: str = "pending"
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    media_id: str = ""
    permalink: str = ""
    error: str = ""
    image_urls: list = field(default_factory=list)   # 호스팅된 공개 URL (재시도 때 재사용)
    posted: dict = field(default_factory=dict)       # 플랫폼별 결과 {"instagram": {"id", "url"}, ...}


class DraftStore:
    def __init__(self, root: Path):
        self.root = root / "drafts"
        self.root.mkdir(parents=True, exist_ok=True)

    def dir(self, draft_id: str) -> Path:
        return self.root / draft_id

    def images(self, draft_id: str) -> list[Path]:
        return sorted(self.dir(draft_id).glob("*.jpg"))

    def photos(self, draft_id: str) -> list[Path]:
        """사진 카드 배경 사진 (kind == 'photo')."""
        return sorted((self.dir(draft_id) / "photos").glob("*.jpg"))

    def copy_photos(self, src_id: str, dst_id: str) -> None:
        import shutil
        dst = self.dir(dst_id) / "photos"
        dst.mkdir(parents=True, exist_ok=True)
        for p in self.photos(src_id):
            shutil.copy2(p, dst / p.name)

    def new(self, card: CardNews, source: str, kind: str = "template") -> Draft:
        d = Draft(id=datetime.now().strftime("%m%d%H%M") + secrets.token_hex(2), card=card, source=source, kind=kind)
        self.save(d)
        return d

    def save(self, d: Draft) -> None:
        self.dir(d.id).mkdir(parents=True, exist_ok=True)
        data = {**d.__dict__, "card": d.card.to_dict()}
        (self.dir(d.id) / "draft.json").write_text(json.dumps(data, ensure_ascii=False, indent=2))

    def get(self, draft_id: str) -> Draft | None:
        f = self.dir(draft_id) / "draft.json"
        if not f.exists():
            return None
        data = json.loads(f.read_text())
        data["card"] = CardNews.from_dict(data["card"])
        return Draft(**data)
