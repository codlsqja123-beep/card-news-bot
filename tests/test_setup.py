""".env 도우미: 값 쓰기, 형식 검사, Cloudinary 한 줄 파싱, 텔레그램 ID 찾기 (네트워크 없음)."""
from cardbot import envfile as E
from cardbot import setup_wizard as W


def test_update_env_keeps_comments(tmp_path):
    env = tmp_path / ".env"
    env.write_text("# 주석\nTELEGRAM_BOT_TOKEN=\n\n# 브랜드\nBRAND_NAME=카드뉴스\n")
    E.update_env({"TELEGRAM_BOT_TOKEN": "123:abc", "NEW_KEY": "x"}, env)
    text = env.read_text()
    assert "# 주석\nTELEGRAM_BOT_TOKEN=123:abc\n" in text and "BRAND_NAME=카드뉴스" in text and text.endswith("NEW_KEY=x\n")
    assert oct(env.stat().st_mode)[-3:] == "600"
    assert E.read_env(env)["TELEGRAM_BOT_TOKEN"] == "123:abc"


def test_checks():
    assert E.check_value("TELEGRAM_BOT_TOKEN", "1234567890:AAHabcdefghijklmnopqrstuvwxyz_123-45") is None
    assert E.check_value("TELEGRAM_BOT_TOKEN", "abc") is not None
    assert E.check_value("TELEGRAM_ALLOWED_USER_IDS", "123, 456") is None
    assert E.check_value("BRAND_COLOR", "blue") is not None
    assert E.mask("abcdefghijkl") == "abcd…ijkl"


def test_cloudinary_url():
    assert E.parse_cloudinary_url("CLOUDINARY_URL=cloudinary://1234:s3cr-et@my-cloud") == {
        "CLOUDINARY_API_KEY": "1234", "CLOUDINARY_API_SECRET": "s3cr-et", "CLOUDINARY_CLOUD_NAME": "my-cloud"}
    assert E.parse_cloudinary_url("cloudinary://<your_api_key>") is None


def test_set_command(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    monkeypatch.setattr(E, "ENV_PATH", env)
    monkeypatch.setattr(E, "EXAMPLE_PATH", tmp_path / "none")
    monkeypatch.setattr(E.update_env, "__defaults__", (env,))
    monkeypatch.setattr(E.read_env, "__defaults__", (env,))
    monkeypatch.setattr(E.ensure_env, "__defaults__", (env,))
    monkeypatch.setattr(W, "telegram_bot_name", lambda t: "studio_bot")
    assert W.cmd_set(["CLOUDINARY_URL=cloudinary://k:s@c", "BRAND_NAME=스튜디오"]) == 0
    assert W.cmd_set(["TELEGRAM_BOT_TOKEN=1234567890:AAHabcdefghijklmnopqrstuvwxyz_123-45"]) == 0
    assert W.cmd_set(["TELEGRAM_BOT_TOKEN=bad"]) == 1
    assert W.cmd_set(["UNKNOWN=1"]) == 1
    vals = E.read_env(env)
    assert vals["CLOUDINARY_CLOUD_NAME"] == "c" and vals["BRAND_NAME"] == "스튜디오"
    assert vals["TELEGRAM_BOT_TOKEN"].startswith("1234567890:")

    monkeypatch.setattr(W, "telegram_senders", lambda t: [(111, "김디자이너"), (222, "박대표")])
    assert W.cmd_telegram_id() == 0
    assert E.read_env(env)["TELEGRAM_ALLOWED_USER_IDS"] == "111,222"


def test_telegram_senders_parsing(monkeypatch):
    class R:
        def json(self):
            return {"ok": True, "result": [
                {"message": {"from": {"id": 5, "first_name": "민", "username": "min"}}},
                {"message": {"from": {"id": 9, "is_bot": True}}},
                {"message": {"from": {"id": 5, "first_name": "민"}}}]}
    monkeypatch.setattr(W.httpx, "get", lambda *a, **k: R())
    assert W.telegram_senders("t") == [(5, "민")]
