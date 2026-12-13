"""설정 로딩: 모든 값은 .env(또는 환경변수)에서 읽는다. 키를 코드에 적지 않는다."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def _get(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _ids(raw: str) -> set[int]:
    return {int(x) for x in raw.replace(" ", "").split(",") if x}


@dataclass
class Settings:
    telegram_token: str = field(default_factory=lambda: _get("TELEGRAM_BOT_TOKEN"))
    allowed_user_ids: set[int] = field(default_factory=lambda: _ids(_get("TELEGRAM_ALLOWED_USER_IDS")))

    ig_access_token: str = field(default_factory=lambda: _get("IG_ACCESS_TOKEN"))
    ig_user_id: str = field(default_factory=lambda: _get("IG_USER_ID"))
    ig_api_version: str = field(default_factory=lambda: _get("IG_API_VERSION", "v27.0"))
    ig_ai_label: bool = field(default_factory=lambda: _get("IG_AI_LABEL", "false").lower() == "true")

    threads_access_token: str = field(default_factory=lambda: _get("THREADS_ACCESS_TOKEN"))
    threads_user_id: str = field(default_factory=lambda: _get("THREADS_USER_ID"))

    cloudinary_cloud_name: str = field(default_factory=lambda: _get("CLOUDINARY_CLOUD_NAME"))
    cloudinary_api_key: str = field(default_factory=lambda: _get("CLOUDINARY_API_KEY"))
    cloudinary_api_secret: str = field(default_factory=lambda: _get("CLOUDINARY_API_SECRET"))

    anthropic_enabled: bool = field(
        default_factory=lambda: bool(_get("ANTHROPIC_API_KEY")) or _get("USE_CLAUDE", "false").lower() == "true"
    )
    claude_model: str = field(default_factory=lambda: _get("CLAUDE_MODEL", "claude-opus-5-5"))

    brand_name: str = field(default_factory=lambda: _get("BRAND_NAME", "카드뉴스"))
    brand_handle: str = field(default_factory=lambda: _get("BRAND_HANDLE", ""))
    brand_color: str = field(default_factory=lambda: _get("BRAND_COLOR", "#2B59FF"))

    dry_run: bool = field(default_factory=lambda: _get("DRY_RUN", "false").lower() == "true")

    data_dir: Path = field(default_factory=lambda: Path(_get("DATA_DIR", str(ROOT / "data"))))

    @property
    def instagram_enabled(self) -> bool:
        return bool(self.ig_access_token)

    @property
    def threads_enabled(self) -> bool:
        return bool(self.threads_access_token)

    def missing(self) -> list[str]:
        """봇 실행에 꼭 필요한데 비어 있는 항목."""
        need = {
            "TELEGRAM_BOT_TOKEN": self.telegram_token,
            "TELEGRAM_ALLOWED_USER_IDS": self.allowed_user_ids,
            "IG_ACCESS_TOKEN 또는 THREADS_ACCESS_TOKEN": self.ig_access_token or self.threads_access_token,
            "CLOUDINARY_CLOUD_NAME": self.cloudinary_cloud_name,
            "CLOUDINARY_API_KEY": self.cloudinary_api_key,
            "CLOUDINARY_API_SECRET": self.cloudinary_api_secret,
        }
        if self.dry_run:  # 테스트 모드: 텔레그램만 있으면 된다
            need = {k: v for k, v in need.items() if k.startswith("TELEGRAM")}
        return [k for k, v in need.items() if not v]
