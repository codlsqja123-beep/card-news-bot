""".env 읽기·쓰기 (주석과 순서는 그대로 두고 값만 바꾼다)."""
from __future__ import annotations

import re
from pathlib import Path

from .config import ROOT

ENV_PATH = ROOT / ".env"
EXAMPLE_PATH = ROOT / ".env.example"

KNOWN_KEYS = [
    "DRY_RUN", "TELEGRAM_BOT_TOKEN", "TELEGRAM_ALLOWED_USER_IDS",
    "IG_ACCESS_TOKEN", "IG_USER_ID", "IG_API_VERSION", "IG_AI_LABEL",
    "THREADS_ACCESS_TOKEN", "THREADS_USER_ID",
    "CLOUDINARY_CLOUD_NAME", "CLOUDINARY_API_KEY", "CLOUDINARY_API_SECRET",
    "ANTHROPIC_API_KEY", "CLAUDE_MODEL", "BRAND_NAME", "BRAND_HANDLE", "BRAND_COLOR",
]


def ensure_env(path: Path = ENV_PATH) -> Path:
    if not path.exists():
        path.write_text(EXAMPLE_PATH.read_text() if EXAMPLE_PATH.exists() else "")
    path.chmod(0o600)  # 본인만 읽을 수 있게
    return path


def read_env(path: Path = ENV_PATH) -> dict[str, str]:
    values = {}
    if path.exists():
        for line in path.read_text().splitlines():
            m = re.match(r"^\s*([A-Z0-9_]+)\s*=(.*)$", line)
            if m:
                values[m.group(1)] = m.group(2).strip()
    return values


def update_env(updates: dict[str, str], path: Path = ENV_PATH) -> None:
    """KEY=값 줄을 바꾸고, 없는 키는 맨 아래에 추가한다."""
    ensure_env(path)
    lines = path.read_text().splitlines()
    done = set()
    for i, line in enumerate(lines):
        m = re.match(r"^\s*([A-Z0-9_]+)\s*=", line)
        if m and m.group(1) in updates:
            lines[i] = f"{m.group(1)}={updates[m.group(1)]}"
            done.add(m.group(1))
    for k, v in updates.items():
        if k not in done:
            lines.append(f"{k}={v}")
    path.write_text("\n".join(lines) + "\n")
    path.chmod(0o600)


def mask(value: str) -> str:
    if not value:
        return "(비어 있음)"
    if len(value) <= 8:
        return "****"
    return f"{value[:4]}…{value[-4:]}"


# ---------------- 값 형식 검사 ----------------

def check_value(key: str, value: str) -> str | None:
    """형식이 이상하면 이유를, 괜찮으면 None."""
    if key == "TELEGRAM_BOT_TOKEN" and not re.fullmatch(r"\d{5,}:[A-Za-z0-9_-]{30,}", value):
        return "텔레그램 봇 토큰은 '숫자:영문자' 모양입니다. 예) 1234567890:AAH..."
    if key == "TELEGRAM_ALLOWED_USER_IDS" and not re.fullmatch(r"\d+(,\d+)*", value.replace(" ", "")):
        return "텔레그램 ID는 숫자입니다. 여러 명이면 쉼표로 구분하세요. 예) 123456789,987654321"
    if key in ("IG_ACCESS_TOKEN", "THREADS_ACCESS_TOKEN", "CLOUDINARY_API_SECRET") and (len(value) < 20 or " " in value):
        return "토큰이 너무 짧거나 공백이 들어 있습니다. 앞뒤를 빠짐없이 복사했는지 확인하세요."
    if key == "BRAND_COLOR" and not re.fullmatch(r"#[0-9A-Fa-f]{6}", value):
        return "색은 #RRGGBB 모양입니다. 예) #2B59FF"
    if key == "ANTHROPIC_API_KEY" and not value.startswith("sk-ant-"):
        return "Anthropic API 키는 sk-ant- 로 시작합니다."
    return None


def parse_cloudinary_url(url: str) -> dict[str, str] | None:
    """Cloudinary 대시보드의 'API environment variable' (cloudinary://키:시크릿@클라우드이름) 한 줄을 세 값으로."""
    m = re.match(r"^(?:CLOUDINARY_URL=)?cloudinary://([^:]+):([^@]+)@([^/\s]+)$", url.strip())
    if not m:
        return None
    return {"CLOUDINARY_API_KEY": m.group(1), "CLOUDINARY_API_SECRET": m.group(2), "CLOUDINARY_CLOUD_NAME": m.group(3)}
