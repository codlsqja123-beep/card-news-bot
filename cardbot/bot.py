"""텔레그램 검토·승인 봇.

흐름: 원고/주제 전송 → 카드 렌더 → 미리보기 + [업로드][수정][다시 생성][취소]
      → 업로드 승인 시 이미지 호스팅 → 인스타 캐러셀 발행 → 링크 회신
"""
from __future__ import annotations

import asyncio
import logging

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, InputMediaPhoto, Update
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler, ContextTypes,
                          MessageHandler, filters)

from . import content as C
from .config import Settings
from .hosting import HostingError, upload_images
from .instagram import InstagramClient, InstagramError, TokenStore
from .render import render_cards
from .storage import Draft, DraftStore

log = logging.getLogger("cardbot")

HELP = """카드뉴스 검토·승인 봇입니다.

① 원고를 보내면 그대로 카드로 만듭니다.
② 주제나 자료(기사 본문 등)만 보내면 AI가 원고를 씁니다. (Claude 설정 시)
③ 미리보기를 보고 [인스타 업로드]를 누르면 바로 게시됩니다.

명령어
/help 사용법   /status 인스타 연결 확인   /myid 내 텔레그램 ID

""" + C.MANUAL_HELP


async def cmd_myid(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(
        f"내 텔레그램 ID: {update.effective_user.id}\n.env의 TELEGRAM_ALLOWED_USER_IDS에 넣으세요.")


class CardBot:
    def __init__(self, settings: Settings):
        self.s = settings
        self.store = DraftStore(settings.data_dir)
        self.ig = InstagramClient(
            TokenStore(settings.data_dir / "ig_token.json", settings.ig_access_token),
            user_id=settings.ig_user_id, version=settings.ig_api_version, ai_label=settings.ig_ai_label,
        )

    # ---------- 공통 ----------
    def keyboard(self, draft_id: str) -> InlineKeyboardMarkup:
        row2 = [InlineKeyboardButton("✏️ 수정", callback_data=f"edit:{draft_id}")]
        if self.s.anthropic_enabled:
            row2.append(InlineKeyboardButton("🔁 다시 생성", callback_data=f"regen:{draft_id}"))
        row2.append(InlineKeyboardButton("❌ 취소", callback_data=f"cancel:{draft_id}"))
        return InlineKeyboardMarkup([[InlineKeyboardButton("✅ 인스타 업로드", callback_data=f"approve:{draft_id}")], row2])

    async def _build_card(self, text: str, previous: C.CardNews | None = None) -> C.CardNews:
        if C.looks_manual(text):
            return C.parse_manual(text)
        if not self.s.anthropic_enabled:
            raise C.ContentError("AI 원고 생성이 꺼져 있습니다. 아래 형식으로 원고를 보내 주세요.\n\n" + C.MANUAL_HELP)
        return await asyncio.to_thread(C.generate_with_claude, text, self.s.claude_model, previous)

    async def _send_preview(self, chat_id: int, draft: Draft, context: ContextTypes.DEFAULT_TYPE) -> None:
        paths = await asyncio.to_thread(render_cards, draft.card, self.store.dir(draft.id),
                                        self.s.brand_name, self.s.brand_handle, self.s.brand_color)
        media = [InputMediaPhoto(p.read_bytes()) for p in paths]
        await context.bot.send_media_group(chat_id, media)  # 최대 10장
        caption = draft.card.full_caption() or "(캡션 없음)"
        await context.bot.send_message(
            chat_id,
            f"📝 초안 {draft.id} · 카드 {len(paths)}장\n\n[캡션 미리보기]\n{caption[:3500]}",
            reply_markup=self.keyboard(draft.id),
        )

    # ---------- 명령어 ----------
    async def cmd_help(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await update.effective_message.reply_text(HELP)

    async def cmd_status(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        try:
            me = await asyncio.to_thread(self.ig.me)
            limit = await asyncio.to_thread(self.ig.publishing_limit)
            usage = (limit.get("data") or [{}])[0].get("quota_usage", "?")
            await update.effective_message.reply_text(f"✅ 인스타 연결됨: @{me.get('username')}\n최근 24시간 API 발행 수: {usage}")
        except InstagramError as e:
            await update.effective_message.reply_text(f"⚠️ 인스타 연결 실패: {e}")

    # ---------- 메시지 ----------
    async def on_text(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.effective_message
        text = msg.text or ""
        editing_id = context.user_data.pop("editing", None)
        notice = await msg.reply_text("⏳ 수정본을 만드는 중…" if editing_id else "⏳ 카드뉴스를 만드는 중…")
        try:
            if editing_id and (old := self.store.get(editing_id)) and old.status == "pending":
                card = await self._build_card(text, previous=old.card)
                old.status = "cancelled"
                self.store.save(old)
            else:
                card = await self._build_card(text)
            draft = self.store.new(card, source=text)
            await self._send_preview(msg.chat_id, draft, context)
            await notice.delete()
        except C.ContentError as e:
            await notice.edit_text(f"⚠️ {e}")
        except Exception as e:  # 렌더링 등 예기치 못한 오류
            log.exception("draft failed")
            await notice.edit_text(f"⚠️ 카드 생성 실패: {e}")

    # ---------- 버튼 ----------
    async def on_button(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        q = update.callback_query
        if update.effective_user.id not in self.s.allowed_user_ids:
            await q.answer("권한이 없습니다.", show_alert=True)
            return
        action, _, draft_id = (q.data or "").partition(":")
        draft = self.store.get(draft_id)
        if not draft:
            await q.answer("초안을 찾을 수 없습니다.", show_alert=True)
            return
        if draft.status != "pending":
            await q.answer(f"이미 처리된 초안입니다 ({draft.status}).", show_alert=True)
            return
        await q.answer()

        if action == "cancel":
            draft.status = "cancelled"
            self.store.save(draft)
            await q.edit_message_text(f"❌ 초안 {draft.id} 취소됨")
        elif action == "edit":
            context.user_data["editing"] = draft.id
            hint = "수정 요청을 보내 주세요. 예) 3장 본문을 더 짧게, 표지 제목 바꿔줘" if self.s.anthropic_enabled \
                else "고친 원고 전체를 다시 보내 주세요."
            await q.message.reply_text(f"✏️ 초안 {draft.id} 수정\n{hint}\n(원고 형식으로 보내면 그 원고로 교체합니다)")
        elif action == "regen":
            await q.edit_message_reply_markup(None)
            draft.status = "cancelled"
            self.store.save(draft)
            notice = await q.message.reply_text("⏳ 다시 생성하는 중…")
            try:
                card = await asyncio.to_thread(C.generate_with_claude, draft.source, self.s.claude_model, None) \
                    if not C.looks_manual(draft.source) else draft.card
                new = self.store.new(card, source=draft.source)
                await self._send_preview(q.message.chat_id, new, context)
                await notice.delete()
            except Exception as e:
                await notice.edit_text(f"⚠️ 다시 생성 실패: {e}")
        elif action == "approve":
            await self._publish(q, draft)

    async def _publish(self, q, draft: Draft) -> None:
        draft.status = "publishing"  # 중복 클릭 방지
        self.store.save(draft)
        await q.edit_message_text(f"🚀 초안 {draft.id} 인스타 업로드 중…")
        try:
            urls = await asyncio.to_thread(upload_images, self.store.images(draft.id), self.s.cloudinary_cloud_name,
                                           self.s.cloudinary_api_key, self.s.cloudinary_api_secret)
            media_id = await asyncio.to_thread(self.ig.publish_carousel, urls, draft.card.full_caption())
            draft.media_id, draft.status = media_id, "published"
            draft.permalink = await asyncio.to_thread(self.ig.permalink, media_id)
            self.store.save(draft)
            await q.edit_message_text(f"✅ 업로드 완료: {draft.card.title}\n{draft.permalink or media_id}")
        except (HostingError, InstagramError) as e:
            draft.status, draft.error = "pending", str(e)  # 다시 시도할 수 있게 되돌림
            self.store.save(draft)
            await q.edit_message_text(f"⚠️ 업로드 실패: {e}\n\n다시 시도하려면 아래 버튼을 누르세요.",
                                      reply_markup=self.keyboard(draft.id))

    # ---------- 토큰 자동 갱신 ----------
    async def job_refresh_token(self, context: ContextTypes.DEFAULT_TYPE) -> None:
        try:
            days = (await asyncio.to_thread(self.ig.refresh_token) or 0) // 86400
            log.info("IG token refreshed, valid %s days", days)
        except InstagramError as e:
            log.warning("token refresh failed: %s", e)
            for uid in self.s.allowed_user_ids:
                await context.bot.send_message(uid, f"⚠️ 인스타 토큰 갱신 실패: {e}\n토큰이 만료되면 새로 발급해 .env에 넣어야 합니다.")

    # ---------- 조립 ----------
    def build(self) -> Application:
        app = Application.builder().token(self.s.telegram_token).concurrent_updates(True).build()
        allowed = filters.User(user_id=self.s.allowed_user_ids)
        app.add_handler(CommandHandler("myid", cmd_myid))  # ID 확인은 누구나 가능
        app.add_handler(CommandHandler(["start", "help"], self.cmd_help, filters=allowed))
        app.add_handler(CommandHandler("status", self.cmd_status, filters=allowed))
        app.add_handler(MessageHandler(allowed & filters.TEXT & ~filters.COMMAND, self.on_text))
        app.add_handler(CallbackQueryHandler(self.on_button))  # 버튼은 아래에서 사용자 확인
        app.job_queue.run_repeating(self.job_refresh_token, interval=24 * 3600, first=3600)
        return app


def run() -> None:
    logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    s = Settings()
    if not s.telegram_token:
        raise SystemExit("❌ .env에 TELEGRAM_BOT_TOKEN이 없습니다. README 1단계를 먼저 해 주세요.")
    if not s.allowed_user_ids:
        # 설정 모드: 아직 내 ID를 모를 때 /myid 만 응답한다
        log.info("설정 모드 — 텔레그램에서 봇에게 /myid 를 보내 ID를 확인하세요.")
        app = Application.builder().token(s.telegram_token).build()
        app.add_handler(CommandHandler(["myid", "start"], cmd_myid))
        app.run_polling(allowed_updates=Update.ALL_TYPES)
        return
    if missing := s.missing():
        raise SystemExit("❌ .env에 다음 값이 비어 있습니다: " + ", ".join(missing) + "\nREADME의 설정 순서를 따라 채워 주세요.")
    bot = CardBot(s)
    log.info("봇 시작 — 텔레그램에서 /help 를 보내 보세요.")
    bot.build().run_polling(allowed_updates=Update.ALL_TYPES)
