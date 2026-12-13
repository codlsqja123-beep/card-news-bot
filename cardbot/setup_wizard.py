"""설정 도우미.

  python -m cardbot setup              # 질문에 답하면서 .env 채우기 (파일을 직접 열 필요 없음)
  python -m cardbot set KEY=값 ...     # 값 하나씩 넣기 (Claude Code가 대신 넣을 때도 이것을 쓴다)
  python -m cardbot telegram-id        # 봇에게 메시지를 보낸 사람의 텔레그램 ID 찾기
"""
from __future__ import annotations

import sys

import httpx

from . import envfile as E


# ---------------- 연결 확인 도우미 ----------------

def telegram_bot_name(token: str) -> str | None:
    try:
        r = httpx.get(f"https://api.telegram.org/bot{token}/getMe", timeout=15).json()
        return r["result"]["username"] if r.get("ok") else None
    except (httpx.HTTPError, ValueError, KeyError):
        return None


def telegram_senders(token: str) -> list[tuple[int, str]]:
    """최근에 봇에게 메시지를 보낸 사람들 (ID, 이름). 봇이 실행 중이면 비어 있을 수 있다."""
    try:
        r = httpx.get(f"https://api.telegram.org/bot{token}/getUpdates", timeout=15).json()
    except (httpx.HTTPError, ValueError):
        return []
    seen: dict[int, str] = {}
    for u in r.get("result", []):
        msg = u.get("message") or u.get("edited_message") or {}
        frm = msg.get("from") or {}
        if frm.get("id") and not frm.get("is_bot"):
            name = " ".join(x for x in (frm.get("first_name"), frm.get("last_name")) if x)
            seen[frm["id"]] = name + (f" (@{frm['username']})" if frm.get("username") else "")
    return list(seen.items())


def instagram_account(token: str) -> tuple[str, str] | None:
    try:
        r = httpx.get("https://graph.instagram.com/v27.0/me", params={"fields": "user_id,username", "access_token": token},
                      timeout=15).json()
        info = r["data"][0] if "data" in r else r
        return str(info["user_id"]), info["username"]
    except (httpx.HTTPError, ValueError, KeyError, IndexError):
        return None


def threads_account(token: str) -> tuple[str, str] | None:
    try:
        r = httpx.get("https://graph.threads.com/v1.0/me", params={"fields": "id,username", "access_token": token},
                      timeout=15).json()
        return str(r["id"]), r["username"]
    except (httpx.HTTPError, ValueError, KeyError):
        return None


# ---------------- 비대화형: set / telegram-id ----------------

def cmd_set(args: list[str]) -> int:
    if not args:
        print("사용법: python -m cardbot set KEY=값 [KEY=값 ...]\n"
              "예) python -m cardbot set TELEGRAM_BOT_TOKEN=123:ABC\n"
              "    python -m cardbot set CLOUDINARY_URL=cloudinary://키:시크릿@클라우드이름")
        return 1
    updates: dict[str, str] = {}
    for arg in args:
        key, sep, value = arg.partition("=")
        key, value = key.strip().upper(), value.strip().strip('"').strip("'")
        if not sep or not value:
            print(f"❌ '{arg}' — KEY=값 모양으로 넣어 주세요.")
            return 1
        if key == "CLOUDINARY_URL":
            parsed = E.parse_cloudinary_url(value)
            if not parsed:
                print("❌ CLOUDINARY_URL 모양이 아닙니다. cloudinary://키:시크릿@클라우드이름")
                return 1
            updates.update(parsed)
            continue
        if key not in E.KNOWN_KEYS:
            print(f"❌ 모르는 항목: {key}\n   가능한 항목: {', '.join(E.KNOWN_KEYS)}")
            return 1
        if problem := E.check_value(key, value):
            print(f"❌ {key}: {problem}")
            return 1
        updates[key] = value.replace(" ", "") if key == "TELEGRAM_ALLOWED_USER_IDS" else value
    E.update_env(updates)
    for k, v in updates.items():
        print(f"✅ {k} = {E.mask(v) if 'TOKEN' in k or 'SECRET' in k or 'KEY' in k else v}")
    # 넣은 값이 실제로 동작하는지 바로 확인
    if "TELEGRAM_BOT_TOKEN" in updates:
        name = telegram_bot_name(updates["TELEGRAM_BOT_TOKEN"])
        print(f"   → 텔레그램 봇 확인: @{name}" if name else "   ⚠️ 텔레그램이 이 토큰을 인식하지 못했습니다. 다시 복사해 주세요.")
    if "IG_ACCESS_TOKEN" in updates:
        acc = instagram_account(updates["IG_ACCESS_TOKEN"])
        if acc:
            E.update_env({"IG_USER_ID": acc[0]})
            print(f"   → 인스타 계정 확인: @{acc[1]} (IG_USER_ID 자동 입력)")
        else:
            print("   ⚠️ 인스타그램이 이 토큰을 인식하지 못했습니다. 설정가이드 3단계를 확인하세요.")
    if "THREADS_ACCESS_TOKEN" in updates:
        acc = threads_account(updates["THREADS_ACCESS_TOKEN"])
        if acc:
            E.update_env({"THREADS_USER_ID": acc[0]})
            print(f"   → 스레드 계정 확인: @{acc[1]} (THREADS_USER_ID 자동 입력)")
        else:
            print("   ⚠️ 스레드가 이 토큰을 인식하지 못했습니다. 설정가이드 4단계를 확인하세요.")
    return 0


def cmd_telegram_id(save: bool = True) -> int:
    token = E.read_env().get("TELEGRAM_BOT_TOKEN", "")
    if not token:
        print("❌ 먼저 텔레그램 봇 토큰을 넣어 주세요.")
        return 1
    senders = telegram_senders(token)
    if not senders:
        print("아직 봇에게 온 메시지가 없습니다.\n"
              "텔레그램에서 내 봇을 열고 아무 말이나 (예: 안녕) 보낸 뒤 다시 실행하세요.\n"
              "(봇이 이미 실행 중이면 끄고 다시 해 주세요)")
        return 1
    for uid, name in senders:
        print(f"• {name}: {uid}")
    if save:
        ids = ",".join(str(uid) for uid, _ in senders)
        E.update_env({"TELEGRAM_ALLOWED_USER_IDS": ids})
        print(f"✅ TELEGRAM_ALLOWED_USER_IDS = {ids}  (이 사람들만 승인 버튼을 누를 수 있습니다)")
    return 0


# ---------------- 대화형: setup ----------------

def _ask(prompt: str, current: str = "", secret: bool = False) -> str:
    shown = E.mask(current) if secret else (current or "(비어 있음)")
    answer = input(f"{prompt}\n  지금 값: {shown}\n  붙여넣기 후 Enter (그대로 두려면 그냥 Enter) > ").strip()
    print()
    return answer


def _section(title: str, lines: list[str]) -> None:
    print("\n" + "━" * 56 + f"\n {title}\n" + "━" * 56)
    for line in lines:
        print(" " + line)
    print()


def run_setup() -> int:
    E.ensure_env()
    env = E.read_env()
    print("\n카드뉴스 봇 설정 도우미입니다. 질문에 답하면 .env 파일이 자동으로 채워집니다.")
    print("자세한 발급 방법은 '설정가이드.md'에 그림 없이 단계별로 적혀 있습니다.\n")

    # 1. 텔레그램 토큰
    _section("1/6 텔레그램 봇 토큰 (필수)", [
        "① 텔레그램에서 @BotFather 검색 → 대화 시작",
        "② /newbot 입력 → 봇 이름 입력 (예: 우리회사 카드뉴스)",
        "③ 봇 아이디 입력 — 반드시 bot 으로 끝나야 함 (예: ourstudio_card_bot)",
        "④ 답장에 나오는 '1234567890:AAH...' 모양의 토큰을 복사",
    ])
    while True:
        v = _ask("텔레그램 봇 토큰", env.get("TELEGRAM_BOT_TOKEN", ""), secret=True)
        if not v:
            break
        if problem := E.check_value("TELEGRAM_BOT_TOKEN", v):
            print(f"  ⚠️ {problem}\n")
            continue
        name = telegram_bot_name(v)
        if not name:
            print("  ⚠️ 텔레그램이 이 토큰을 인식하지 못했습니다. 다시 복사해 주세요.\n")
            continue
        E.update_env({"TELEGRAM_BOT_TOKEN": v})
        env["TELEGRAM_BOT_TOKEN"] = v
        print(f"  ✅ 봇 확인: @{name}\n")
        break

    # 2. 텔레그램 ID 자동 찾기
    token = env.get("TELEGRAM_BOT_TOKEN", "")
    if token:
        _section("2/6 승인할 사람 등록 (필수)", [
            f"텔레그램에서 내 봇(@{telegram_bot_name(token) or '봇'})을 열고 '시작' 또는 아무 말이나 보내 주세요.",
            "승인 버튼을 누를 사람이 여럿이면 모두 한 번씩 보내면 함께 등록됩니다.",
        ])
        while True:
            input("  보냈으면 Enter > ")
            senders = telegram_senders(token)
            if senders:
                for uid, name in senders:
                    print(f"  • {name}: {uid}")
                ids = ",".join(str(uid) for uid, _ in senders)
                E.update_env({"TELEGRAM_ALLOWED_USER_IDS": ids})
                print(f"  ✅ 등록됨: {ids}\n")
                break
            if input("  아직 메시지가 안 보입니다. 다시 확인할까요? (Enter=다시, n=건너뛰기) > ").strip().lower() == "n":
                break

    # 3. 인스타그램
    _section("3/6 인스타그램 토큰 (인스타에 올릴 때)", [
        "발급 방법: 설정가이드.md 의 '3단계 · 인스타그램' (10~15분)",
        "Meta 개발자 앱 → Instagram → API setup with Instagram login → Generate token 에서 복사",
        "인스타를 안 쓰면 그냥 Enter",
    ])
    while (v := _ask("인스타그램 액세스 토큰", env.get("IG_ACCESS_TOKEN", ""), secret=True)):
        acc = instagram_account(v)
        if acc:
            E.update_env({"IG_ACCESS_TOKEN": v, "IG_USER_ID": acc[0]})
            print(f"  ✅ 인스타 계정 확인: @{acc[1]}\n")
            break
        print("  ⚠️ 인스타그램이 이 토큰을 인식하지 못했습니다. 끝까지 복사했는지, 계정이 앱에 추가됐는지 확인하세요.\n")

    # 4. 스레드
    _section("4/6 스레드 토큰 (스레드에 올릴 때)", [
        "발급 방법: 설정가이드.md 의 '4단계 · 스레드' (10분)",
        "스레드를 안 쓰면 그냥 Enter",
    ])
    while (v := _ask("스레드 액세스 토큰", env.get("THREADS_ACCESS_TOKEN", ""), secret=True)):
        acc = threads_account(v)
        if acc:
            E.update_env({"THREADS_ACCESS_TOKEN": v, "THREADS_USER_ID": acc[0]})
            print(f"  ✅ 스레드 계정 확인: @{acc[1]}\n")
            break
        print("  ⚠️ 스레드가 이 토큰을 인식하지 못했습니다. 60일짜리 토큰인지, 테스터 초대를 수락했는지 확인하세요.\n")

    # 5. Cloudinary
    _section("5/6 Cloudinary (실제 게시할 때 필수, 무료)", [
        "cloudinary.com 가입 → 왼쪽 아래 톱니바퀴(Settings) → API Keys",
        "'API environment variable' 한 줄 (cloudinary://로 시작) 을 통째로 복사해 붙여 넣으세요.",
    ])
    while (v := _ask("CLOUDINARY_URL (cloudinary://...)", env.get("CLOUDINARY_API_KEY", ""), secret=True)):
        parsed = E.parse_cloudinary_url(v)
        if parsed:
            E.update_env(parsed)
            print(f"  ✅ Cloudinary 저장 (클라우드 이름: {parsed['CLOUDINARY_CLOUD_NAME']})\n")
            break
        print("  ⚠️ cloudinary://키:시크릿@클라우드이름 모양이 아닙니다. <your_api_key> 같은 부분이 실제 값으로 바뀐 줄인지 확인하세요.\n")

    # 6. AI & 브랜드
    _section("6/6 AI 키와 브랜드 (선택)", [
        "Anthropic API 키: console.anthropic.com → API Keys → Create Key (유료 충전식, 없으면 Enter)",
    ])
    while (v := _ask("Anthropic API 키 (sk-ant-...)", env.get("ANTHROPIC_API_KEY", ""), secret=True)):
        if problem := E.check_value("ANTHROPIC_API_KEY", v):
            print(f"  ⚠️ {problem}\n")
            continue
        E.update_env({"ANTHROPIC_API_KEY": v})
        print("  ✅ 저장\n")
        break
    for key, label in [("BRAND_NAME", "브랜드 이름 (카드 하단 표시, 예: 스튜디오 노트)"),
                       ("BRAND_HANDLE", "인스타 아이디 (예: @studio_note)"),
                       ("BRAND_COLOR", "브랜드 색 (예: #2B59FF)")]:
        v = _ask(label, env.get(key, ""))
        if v and not (key == "BRAND_COLOR" and E.check_value(key, v)):
            E.update_env({key: v})

    env = E.read_env()
    live = input("실제로 게시할까요? 처음이면 테스트 모드를 권합니다. (y=실제 게시, Enter=테스트 모드) > ").strip().lower() == "y"
    E.update_env({"DRY_RUN": "false" if live else "true"})

    print("\n설정이 저장됐습니다. 상태를 확인합니다…\n")
    return 0


def main(args: list[str]) -> int:
    cmd = args[0] if args else "setup"
    if cmd == "setup":
        return run_setup()
    if cmd == "set":
        return cmd_set(args[1:])
    if cmd == "telegram-id":
        return cmd_telegram_id()
    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
