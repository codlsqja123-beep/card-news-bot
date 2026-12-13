"""실행 방법
  python -m cardbot              봇 실행
  python -m cardbot setup        설정 도우미 (질문에 답하면 .env 자동 작성)
  python -m cardbot set KEY=값   값 하나 넣기 (예: set TELEGRAM_BOT_TOKEN=123:ABC)
  python -m cardbot telegram-id  봇에게 메시지 보낸 사람의 ID를 찾아 등록
  python -m cardbot submit 원고.json 사진...  Claude Code가 만든 카드뉴스를 텔레그램 승인 대기로 보내기 (--preview: 이미지만)
  python -m cardbot check        키·연결 상태 점검 (게시하지 않음)
  python -m cardbot preview 원고.txt   카드 이미지만 만들어 보기
"""
from __future__ import annotations

import sys
from pathlib import Path


def check() -> None:
    """키·연결 상태 점검 (아무것도 게시하지 않는다)."""
    from dotenv import load_dotenv

    from .config import ROOT, Settings
    from .instagram import InstagramClient, InstagramError, TokenStore
    from .threads import ThreadsClient, ThreadsError

    load_dotenv(ROOT / ".env", override=True)  # 방금 setup/set으로 바뀐 값 반영
    s = Settings()
    ok = True
    for name, val in [("TELEGRAM_BOT_TOKEN", s.telegram_token), ("TELEGRAM_ALLOWED_USER_IDS", s.allowed_user_ids),
                      ("IG_ACCESS_TOKEN 또는 THREADS_ACCESS_TOKEN", s.ig_access_token or s.threads_access_token),
                      ("CLOUDINARY_CLOUD_NAME", s.cloudinary_cloud_name),
                      ("CLOUDINARY_API_KEY", s.cloudinary_api_key), ("CLOUDINARY_API_SECRET", s.cloudinary_api_secret)]:
        print(f"{'✅' if val else '❌'} {name}")
        ok &= bool(val)
    print(f"{'✅' if s.anthropic_enabled else '➖'} AI 원고 생성 (선택) — {'켜짐' if s.anthropic_enabled else '꺼짐: 원고 직접 입력만 가능'}")
    if not s.ig_access_token:
        print("➖ 인스타: IG_ACCESS_TOKEN 없음 (사용 안 함)")
    else:
        try:
            ig = InstagramClient(TokenStore(s.data_dir / "ig_token.json", s.ig_access_token), s.ig_user_id, s.ig_api_version)
            me = ig.me()
            print(f"✅ 인스타 연결: @{me.get('username')} (IG_USER_ID={me.get('user_id')})")
        except InstagramError as e:
            ok = False
            print(f"❌ 인스타 연결 실패: {e}")
    if s.threads_access_token:
        try:
            th = ThreadsClient(TokenStore(s.data_dir / "threads_token.json", s.threads_access_token), s.threads_user_id)
            me = th.me()
            print(f"✅ 스레드 연결: @{me.get('username')} (THREADS_USER_ID={me.get('id')})")
        except ThreadsError as e:
            ok = False
            print(f"❌ 스레드 연결 실패: {e}")
    else:
        print("➖ 스레드: THREADS_ACCESS_TOKEN 없음 (사용 안 함)")
    print("📝 네이버 블로그: 원고 생성만 (설정 불필요)")
    sys.exit(0 if ok else 1)


def preview(path: str) -> None:
    """텔레그램·인스타 없이 원고 파일을 카드 이미지로만 렌더링."""
    from .config import Settings
    from .content import parse_manual
    from .render import render_cards

    s = Settings()
    card = parse_manual(Path(path).read_text())
    out = s.data_dir / "preview"
    for p in render_cards(card, out, s.brand_name, s.brand_handle, s.brand_color):
        print(p)
    print("\n[캡션]\n" + card.full_caption())


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "run"
    if cmd == "run":
        from .bot import run
        run()
    elif cmd in ("setup", "set", "telegram-id"):
        from .setup_wizard import main as wizard
        code = wizard(sys.argv[1:])
        if cmd == "setup" and code == 0:
            check()
        sys.exit(code)
    elif cmd == "submit":
        from .submit import main as submit
        sys.exit(submit(sys.argv[2:]))
    elif cmd == "check":
        check()
    elif cmd == "preview" and len(sys.argv) > 2:
        preview(sys.argv[2])
    else:
        print(__doc__)


main()
