"""텔레그램 검토·승인 봇.

입력 두 가지
  · 글(원고/주제)  → 템플릿으로 카드 이미지 생성
  · 이미지 묶음     → 디자이너가 만든 이미지를 그대로 사용 (사진 설명 = 캡션)
검토  미리보기 + [인스타 게시 + 블로그 원고] [블로그 원고만] [수정] [다시 생성] [취소]
승인  이미지 호스팅 → 인스타·스레드 게시 → 링크 회신 → 네이버 블로그 원고 전송(반자동)
"""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from telegram import (InlineKeyboardButton, InlineKeyboardMarkup, InputMediaDocument, InputMediaPhoto,
                      Message, Update)
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler, ContextTypes,
                          MessageHandler, filters)

from . import blog as B
from . import content as C
from .config import Settings
from .hosting import HostingError, upload_images
from .images import normalize_images, prepare_photos
from .instagram import InstagramClient, InstagramError, TokenStore
from .render import render_cards
from .storage import Draft, DraftStore
from .threads import ThreadsClient, ThreadsError

log = logging.getLogger("cardbot")

MAX_PHOTO_CARDS = 19  # 사진 카드: 표지 + 본문 + 마지막 장 ≤ 20
ALBUM_WAIT = 3.0   # 앨범(여러 장)이 다 도착할 때까지 기다리는 초
MAX_IMAGES = 20    # 인스타 캐러셀 최대 장수

HELP = """카드뉴스 검토·승인 봇입니다.

① 디자인한 이미지를 여러 장 한 번에 보내면 그 순서대로 올립니다.
   · 사진 설명(캡션)에 쓴 글이 인스타 캡션이 됩니다. '태그:' 줄은 해시태그로.
   · 화질을 지키려면 '파일'로 보내세요 (사진으로 보내면 텔레그램이 압축합니다).
   · 미리보기의 [🎨 이 사진으로 카드뉴스 만들기]를 누르면 사진 위에 제목·설명을 얹은
     카드뉴스로 만들어 줍니다. (사진 설명에 원고를 쓰거나, AI가 사진을 보고 작성)
② 글로 원고를 보내면 템플릿으로 카드를 만들어 줍니다.
③ 주제만 보내면 AI가 원고를 씁니다. (Claude 설정 시)

미리보기에서
✅ 인스타·스레드 게시 + 블로그 원고 · 📝 블로그 원고만 · ✏️ 수정 · ❌ 취소

네이버 블로그는 공식 글쓰기 API가 없어 '원고'까지 만들어 드립니다.
받은 제목·본문을 스마트에디터에 붙여 넣고 [📷 사진 N] 자리에 사진을 넣어 발행하세요.

/help 사용법   /status 인스타·스레드 연결 확인   /myid 내 텔레그램 ID

""" + C.MANUAL_HELP


async def cmd_myid(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(
        f"내 텔레그램 ID: {update.effective_user.id}\n.env의 TELEGRAM_ALLOWED_USER_IDS에 넣으세요.")


def _chunks(items: list, n: int = 10):
    for i in range(0, len(items), n):
        yield items[i:i + n]


class CardBot:
    def __init__(self, settings: Settings):
        self.s = settings
        self.store = DraftStore(settings.data_dir)
        self.ig = InstagramClient(
            TokenStore(settings.data_dir / "ig_token.json", settings.ig_access_token),
            user_id=settings.ig_user_id, version=settings.ig_api_version, ai_label=settings.ig_ai_label,
        )
        self.threads = ThreadsClient(
            TokenStore(settings.data_dir / "threads_token.json", settings.threads_access_token),
            user_id=settings.threads_user_id,
        )
        self.albums: dict[int, dict] = {}   # 사용자별로 도착 중인 이미지

    # ---------- 공통 ----------
    def platforms(self) -> list[tuple[str, str]]:
        """(키, 표시 이름) — .env에 토큰이 있는 플랫폼만."""
        out = []
        if self.s.instagram_enabled:
            out.append(("instagram", "인스타"))
        if self.s.threads_enabled:
            out.append(("threads", "스레드"))
        if self.s.dry_run and not out:
            out = [("instagram", "인스타"), ("threads", "스레드")]
        return out

    def keyboard(self, draft: Draft) -> InlineKeyboardMarkup:
        todo = [name for key, name in self.platforms() if key not in draft.posted]
        label = f"✅ {'·'.join(todo)} 게시 + 블로그 원고" if todo else "✅ 블로그 원고"
        rows = [[InlineKeyboardButton(label, callback_data=f"approve:{draft.id}")],
                [InlineKeyboardButton("📝 블로그 원고만", callback_data=f"blog:{draft.id}"),
                 InlineKeyboardButton("✏️ 수정", callback_data=f"edit:{draft.id}")]]
        if draft.kind == "images":
            rows.insert(1, [InlineKeyboardButton("🎨 이 사진으로 카드뉴스 만들기", callback_data=f"cardify:{draft.id}")])
        last = []
        if self.s.anthropic_enabled:
            last.append(InlineKeyboardButton("🔁 다시 생성", callback_data=f"regen:{draft.id}"))
        last.append(InlineKeyboardButton("❌ 취소", callback_data=f"cancel:{draft.id}"))
        rows.append(last)
        return InlineKeyboardMarkup(rows)

    async def _build_card(self, text: str, previous: C.CardNews | None = None) -> C.CardNews:
        if C.looks_manual(text):
            return C.parse_manual(text)
        if not self.s.anthropic_enabled:
            raise C.ContentError("AI 원고 생성이 꺼져 있습니다. 아래 형식으로 원고를 보내 주세요.\n\n" + C.MANUAL_HELP)
        return await asyncio.to_thread(C.generate_with_claude, text, self.s.claude_model, previous)

    async def _photo_card(self, photos: list[Path], text: str, previous: C.CardNews | None = None) -> C.CardNews:
        """사진 카드 원고: 원고 형식이면 그대로, 아니면 AI가 사진을 보고 작성 (text는 메모/수정 요청)."""
        if C.looks_manual(text):
            card = C.parse_manual(text)
            if len(card.slides) > MAX_PHOTO_CARDS - 1:
                raise C.ContentError(f"본문은 최대 {MAX_PHOTO_CARDS - 1}장까지 가능합니다.")
            return card
        if not self.s.anthropic_enabled:
            raise C.ContentError(
                "AI가 꺼져 있어 사진을 보고 글을 쓸 수 없습니다. 사진 순서에 맞춰 원고를 보내 주세요.\n"
                "(첫 블록 = 1번 사진 표지, 다음 블록부터 = 2번, 3번 사진…)\n\n" + C.MANUAL_HELP)
        return await asyncio.to_thread(C.card_from_photos, photos, text, self.s.claude_model, previous)

    async def _cardify(self, q, draft: Draft, context, text: str | None = None) -> None:
        """업로드한 사진 → 사진 위에 글을 얹은 카드뉴스 초안. text가 있으면 그것을 원고/메모로 쓴다."""
        if q.data:
            await q.edit_message_reply_markup(None)
        notice = await q.message.reply_text("⏳ 사진으로 카드뉴스를 만드는 중…")
        try:
            src = sorted((self.store.dir(draft.id) / "src").glob("*"))[:MAX_PHOTO_CARDS]
            new = self.store.new(C.CardNews(title=draft.card.title), source=draft.source, kind="photo")
            photos = await asyncio.to_thread(prepare_photos, src, self.store.dir(new.id) / "photos")
            new.card = await self._photo_card(photos, text if text is not None else draft.source)
            if text is not None:
                new.source = text
            self.store.save(new)
            draft.status = "cancelled"
            self.store.save(draft)
            await self._send_preview(q.message.chat_id, new, context)
            await notice.delete()
        except C.ContentError as e:
            await notice.edit_text(f"⚠️ {e}")
            context.user_data["cardify"] = draft.id  # 다음 메시지를 이 사진들의 원고로 받는다
            await q.message.reply_text("사진 순서에 맞춘 원고를 보내 주시면 그 원고로 카드뉴스를 만듭니다.\n"
                                       "그냥 올리려면 위 초안의 버튼을 쓰세요.", reply_markup=self.keyboard(draft))
        except Exception as e:
            log.exception("cardify failed")
            await notice.edit_text(f"⚠️ 카드뉴스 만들기 실패: {e}")

    async def _send_review(self, chat_id: int, draft: Draft, context: ContextTypes.DEFAULT_TYPE) -> None:
        n = len(self.store.images(draft.id))
        caption = draft.card.full_caption() or "(캡션 없음 — ✏️ 수정으로 캡션을 보내 주세요)"
        await context.bot.send_message(
            chat_id,
            f"📝 초안 {draft.id} · 이미지 {n}장\n\n[캡션 미리보기]\n{caption[:3500]}"
            + (f"\n\n(스레드는 500자까지, 태그는 첫 번째 #{draft.card.hashtags[0]} 하나만 붙습니다)"
               if self.s.threads_enabled and draft.card.hashtags else ""),
            reply_markup=self.keyboard(draft),
        )

    async def _send_preview(self, chat_id: int, draft: Draft, context: ContextTypes.DEFAULT_TYPE) -> None:
        if draft.kind in ("template", "photo"):
            photos = self.store.photos(draft.id) if draft.kind == "photo" else None
            await asyncio.to_thread(render_cards, draft.card, self.store.dir(draft.id),
                                    self.s.brand_name, self.s.brand_handle, self.s.brand_color, photos)
        for group in _chunks(self.store.images(draft.id)):
            media = [InputMediaPhoto(p.read_bytes()) for p in group]
            if len(media) == 1:
                await context.bot.send_photo(chat_id, media[0].media)
            else:
                await context.bot.send_media_group(chat_id, media)
        await self._send_review(chat_id, draft, context)

    # ---------- 명령어 ----------
    async def cmd_help(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await update.effective_message.reply_text(HELP)

    async def cmd_status(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        lines = []
        if self.s.instagram_enabled:
            try:
                me = await asyncio.to_thread(self.ig.me)
                limit = await asyncio.to_thread(self.ig.publishing_limit)
                usage = (limit.get("data") or [{}])[0].get("quota_usage", "?")
                lines.append(f"✅ 인스타: @{me.get('username')} (24시간 게시 {usage}건)")
            except InstagramError as e:
                lines.append(f"⚠️ 인스타 연결 실패: {e}")
        else:
            lines.append("➖ 인스타: 사용 안 함")
        if self.s.threads_enabled:
            try:
                me = await asyncio.to_thread(self.threads.me)
                limit = await asyncio.to_thread(self.threads.publishing_limit)
                usage = (limit.get("data") or [{}])[0].get("quota_usage", "?")
                lines.append(f"✅ 스레드: @{me.get('username')} (24시간 게시 {usage}건)")
            except ThreadsError as e:
                lines.append(f"⚠️ 스레드 연결 실패: {e}")
        else:
            lines.append("➖ 스레드: 사용 안 함")
        lines.append("📝 네이버 블로그: 원고 생성 (반자동)")
        if self.s.dry_run:
            lines.insert(0, "🧪 테스트 모드: 게시하지 않고 내용만 보여 줍니다")
        await update.effective_message.reply_text("\n".join(lines))

    # ---------- 글 메시지 ----------
    async def on_text(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.effective_message
        text = msg.text or ""
        cardify_id = context.user_data.pop("cardify", None)
        if cardify_id and (src := self.store.get(cardify_id)) and src.status == "pending":
            fake_q = type("Q", (), {"data": None, "message": msg})()
            await self._cardify(fake_q, src, context, text=text)
            return
        editing_id = context.user_data.pop("editing", None)
        old = self.store.get(editing_id) if editing_id else None
        if old and old.status == "pending" and old.kind == "images":
            await self._edit_image_caption(msg, old, text, context)
            return
        notice = await msg.reply_text("⏳ 수정본을 만드는 중…" if old else "⏳ 카드뉴스를 만드는 중…")
        try:
            if old and old.status == "pending" and old.kind == "photo":
                card = await self._photo_card(self.store.photos(old.id), text, previous=old.card)
                old.status = "cancelled"
                self.store.save(old)
                draft = self.store.new(card, source=old.source, kind="photo")
                self.store.copy_photos(old.id, draft.id)
                await self._send_preview(msg.chat_id, draft, context)
                await notice.delete()
                return
            if old and old.status == "pending":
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

    async def _edit_image_caption(self, msg: Message, draft: Draft, text: str, context) -> None:
        """이미지 초안의 캡션 수정. '캡션:'으로 시작하거나 AI가 꺼져 있으면 그대로 교체, 아니면 AI에 요청."""
        try:
            if text.startswith("캡션:") or not self.s.anthropic_enabled:
                draft.card.caption, tags = C.parse_caption(text)
                draft.card.hashtags = tags or draft.card.hashtags
            else:
                notice = await msg.reply_text("⏳ 캡션을 고치는 중…")
                note = f"현재 캡션:\n{draft.card.full_caption()}\n\n수정 요청: {text}"
                new = await asyncio.to_thread(C.caption_from_images, self.store.images(draft.id), note, self.s.claude_model)
                draft.card.caption, draft.card.hashtags = new.caption, new.hashtags
                await notice.delete()
            self.store.save(draft)
            await self._send_review(msg.chat_id, draft, context)
        except C.ContentError as e:
            await msg.reply_text(f"⚠️ {e}")

    # ---------- 이미지 메시지 (앨범 모으기) ----------
    async def on_image(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.effective_message
        uid = update.effective_user.id
        if msg.photo:
            file_id = msg.photo[-1].file_id  # 가장 큰 해상도
        else:
            file_id = msg.document.file_id
        album = self.albums.setdefault(uid, {"items": [], "caption": "", "chat_id": msg.chat_id})
        album["items"].append((msg.message_id, file_id))
        if msg.caption:
            album["caption"] = msg.caption
        for job in context.job_queue.get_jobs_by_name(f"album-{uid}"):
            job.schedule_removal()
        context.job_queue.run_once(self._finish_album, ALBUM_WAIT, name=f"album-{uid}",
                                   chat_id=msg.chat_id, user_id=uid)

    async def _finish_album(self, context: ContextTypes.DEFAULT_TYPE) -> None:
        uid, chat_id = context.job.user_id, context.job.chat_id
        album = self.albums.pop(uid, None)
        if not album:
            return
        items = sorted(album["items"])
        if len(items) > MAX_IMAGES:
            await context.bot.send_message(chat_id, f"⚠️ 인스타 캐러셀은 최대 {MAX_IMAGES}장입니다. 앞의 {MAX_IMAGES}장만 씁니다.")
            items = items[:MAX_IMAGES]
        notice = await context.bot.send_message(chat_id, f"⏳ 이미지 {len(items)}장을 정리하는 중…")
        try:
            caption, tags = C.parse_caption(album["caption"])
            title = caption.split("\n")[0][:40] if caption else "업로드 이미지"
            draft = self.store.new(C.CardNews(title=title, caption=caption, hashtags=tags),
                                   source=album["caption"], kind="images")
            src_dir = self.store.dir(draft.id) / "src"
            src_dir.mkdir(parents=True, exist_ok=True)
            sources: list[Path] = []
            for n, (_, file_id) in enumerate(items, start=1):
                f = await context.bot.get_file(file_id)
                path = src_dir / f"{n:02d}{Path(f.file_path or '').suffix or '.jpg'}"
                await f.download_to_drive(path)
                sources.append(path)
            await asyncio.to_thread(normalize_images, sources, self.store.dir(draft.id))
            if not caption and self.s.anthropic_enabled:
                await notice.edit_text("⏳ 이미지를 보고 캡션을 쓰는 중…")
                new = await asyncio.to_thread(C.caption_from_images, self.store.images(draft.id), "", self.s.claude_model)
                draft.card = new
                self.store.save(draft)
            if len(items) == 1:
                await context.bot.send_message(chat_id, "ℹ️ 1장은 캐러셀이 아니라 단일 게시물로 올라갑니다.")
            await self._send_review(chat_id, draft, context)
            await notice.delete()
        except Exception as e:
            log.exception("album failed")
            await notice.edit_text(f"⚠️ 이미지 처리 실패: {e}")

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
        allowed_states = ("pending", "published") if action == "blog" else ("pending",)
        if draft.status not in allowed_states:
            await q.answer(f"이미 처리된 초안입니다 ({draft.status}).", show_alert=True)
            return
        await q.answer()

        if action == "cancel":
            draft.status = "cancelled"
            self.store.save(draft)
            await q.edit_message_text(f"❌ 초안 {draft.id} 취소됨")
        elif action == "edit":
            context.user_data["editing"] = draft.id
            if draft.kind == "photo":
                hint = ("고칠 점을 보내 주세요. 예) 표지 제목을 더 짧게, 3장 글은 위쪽에\n(원고 형식으로 보내면 그 원고로 교체합니다)"
                        if self.s.anthropic_enabled else "사진 순서에 맞춘 원고 전체를 다시 보내 주세요.")
            elif draft.kind == "images":
                hint = ("새 캡션을 '캡션:'으로 시작해 보내면 그대로 바꾸고, 그냥 요청을 보내면 AI가 고칩니다.\n예) 더 짧고 전문적으로"
                        if self.s.anthropic_enabled else "새 캡션을 보내 주세요. 마지막 줄에 '태그: a, b'로 해시태그를 넣을 수 있습니다.")
            else:
                hint = ("수정 요청을 보내 주세요. 예) 3장 본문을 더 짧게\n(원고 형식으로 보내면 그 원고로 교체합니다)"
                        if self.s.anthropic_enabled else "고친 원고 전체를 다시 보내 주세요.")
            await q.message.reply_text(f"✏️ 초안 {draft.id} 수정\n{hint}")
        elif action == "cardify":
            await self._cardify(q, draft, context)
        elif action == "regen":
            await self._regenerate(q, draft, context)
        elif action == "blog":
            await self._send_blog(q.message.chat_id, draft, context)
        elif action == "approve":
            if await self._publish(q, draft):
                await self._send_blog(q.message.chat_id, draft, context)

    async def _regenerate(self, q, draft: Draft, context) -> None:
        await q.edit_message_reply_markup(None)
        notice = await q.message.reply_text("⏳ 다시 생성하는 중…")
        try:
            if draft.kind == "photo":
                draft.status = "cancelled"
                self.store.save(draft)
                card = await self._photo_card(self.store.photos(draft.id), draft.source)
                new = self.store.new(card, source=draft.source, kind="photo")
                self.store.copy_photos(draft.id, new.id)
                await self._send_preview(q.message.chat_id, new, context)
            elif draft.kind == "images":
                new = await asyncio.to_thread(C.caption_from_images, self.store.images(draft.id), draft.source,
                                              self.s.claude_model)
                draft.card.caption, draft.card.hashtags = new.caption, new.hashtags
                self.store.save(draft)
                await self._send_review(q.message.chat_id, draft, context)
            else:
                draft.status = "cancelled"
                self.store.save(draft)
                card = draft.card if C.looks_manual(draft.source) else \
                    await asyncio.to_thread(C.generate_with_claude, draft.source, self.s.claude_model, None)
                new = self.store.new(card, source=draft.source)
                await self._send_preview(q.message.chat_id, new, context)
            await notice.delete()
        except Exception as e:
            await notice.edit_text(f"⚠️ 다시 생성 실패: {e}")

    async def _publish(self, q, draft: Draft) -> bool:
        """아직 안 올라간 플랫폼에 게시. 하나라도 실패하면 재시도 버튼을 남긴다."""
        todo = [(k, n) for k, n in self.platforms() if k not in draft.posted]
        if not todo:
            return True
        if self.s.dry_run:
            return await self._dry_run(q, draft, todo)
        draft.status = "publishing"  # 중복 클릭 방지
        self.store.save(draft)
        await q.edit_message_text(f"🚀 초안 {draft.id} {'·'.join(n for _, n in todo)} 게시 중…")
        errors = []
        try:
            if not draft.image_urls:
                draft.image_urls = await asyncio.to_thread(
                    upload_images, self.store.images(draft.id), self.s.cloudinary_cloud_name,
                    self.s.cloudinary_api_key, self.s.cloudinary_api_secret)
                self.store.save(draft)
        except HostingError as e:
            errors.append(f"이미지 업로드: {e}")
        if not errors:
            for key, name in todo:
                try:
                    if key == "instagram":
                        mid = await asyncio.to_thread(self.ig.publish, draft.image_urls, draft.card.full_caption())
                        url = await asyncio.to_thread(self.ig.permalink, mid)
                    else:
                        mid = await asyncio.to_thread(self.threads.publish, draft.image_urls, draft.card.caption,
                                                      draft.card.hashtags)
                        url = await asyncio.to_thread(self.threads.permalink, mid)
                    draft.posted[key] = {"id": mid, "url": url}
                except (InstagramError, ThreadsError) as e:
                    errors.append(f"{name}: {e}")
                self.store.save(draft)

        names = dict(self.platforms())
        done = "\n".join(f"✅ {names.get(k, k)}: {v['url'] or v['id']}" for k, v in draft.posted.items())
        if errors:
            draft.status, draft.error = "pending", " / ".join(errors)  # 실패한 곳만 다시 시도 가능
            self.store.save(draft)
            await q.edit_message_text(
                f"{done}\n" * bool(done) + "⚠️ 게시 실패\n" + "\n".join(errors) + "\n\n아래 버튼을 누르면 실패한 곳만 다시 올립니다.",
                reply_markup=self.keyboard(draft))
            return False
        draft.status = "published"
        self.store.save(draft)
        await q.edit_message_text(f"🎉 게시 완료: {draft.card.title}\n{done}",
                                  reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton(
                                      "📝 블로그 원고 다시 받기", callback_data=f"blog:{draft.id}")]]))
        return True

    async def _dry_run(self, q, draft: Draft, todo) -> bool:
        """테스트 모드: 아무 데도 올리지 않고 올라갈 내용만 보여 준다."""
        from .threads import fit_text, topic_tag
        n = len(self.store.images(draft.id))
        kind = "캐러셀" if n > 1 else "단일 게시물"
        parts = [f"🧪 테스트 모드 — 실제로 게시하지 않았습니다 (.env의 DRY_RUN=true)\n이미지 {n}장 → {kind}"]
        for key, name in todo:
            if key == "instagram":
                parts.append(f"[{name} 캡션]\n{draft.card.full_caption() or '(없음)'}")
            else:
                tag = topic_tag(draft.card.hashtags)
                parts.append(f"[{name} 본문]\n{fit_text(draft.card.caption) or '(없음)'}\n주제 태그: {tag or '(없음)'}")
        await q.edit_message_text("\n\n".join(parts)[:4000])
        return True

    async def _send_blog(self, chat_id: int, draft: Draft, context: ContextTypes.DEFAULT_TYPE) -> None:
        """네이버 블로그 원고: 사진 파일(번호순) + 제목/본문/태그 + blog.txt."""
        images = self.store.images(draft.id)
        notice = await context.bot.send_message(chat_id, "⏳ 네이버 블로그 원고를 쓰는 중…")
        try:
            if self.s.anthropic_enabled:
                post = await asyncio.to_thread(B.with_claude, draft.card, images, self.s.brand_name, self.s.claude_model)
            else:
                post = B.from_card(draft.card, len(images), self.s.brand_name)
            txt = post.save(self.store.dir(draft.id))
            await notice.edit_text("📝 네이버 블로그 원고\n사진 파일 번호 = 본문의 [📷 사진 N] 번호입니다.")
            named = [(p, f"사진{n:02d}.jpg") for n, p in enumerate(images, start=1)]
            for group in _chunks(named):
                if len(group) == 1:
                    await context.bot.send_document(chat_id, group[0][0].read_bytes(), filename=group[0][1])
                else:
                    await context.bot.send_media_group(
                        chat_id, [InputMediaDocument(p.read_bytes(), filename=name) for p, name in group])
            await context.bot.send_message(chat_id, f"[제목]\n{post.title}")
            body = post.body_text()
            for i in range(0, len(body), 3900):
                await context.bot.send_message(chat_id, ("[본문]\n" if i == 0 else "") + body[i:i + 3900])
            await context.bot.send_message(chat_id, f"[태그]\n{post.tags_text()}")
            await context.bot.send_document(chat_id, txt.read_bytes(), filename=f"블로그원고_{draft.id}.txt",
                                            caption="네이버 블로그 → 글쓰기 → 제목·본문 붙여넣기 → [📷 사진 N] 자리에 사진 N 넣기 → 태그 입력 → 발행")
        except Exception as e:
            log.exception("blog failed")
            await notice.edit_text(f"⚠️ 블로그 원고 생성 실패: {e}")

    # ---------- 토큰 자동 갱신 ----------
    async def job_refresh_token(self, context: ContextTypes.DEFAULT_TYPE) -> None:
        clients = [("인스타", self.ig, self.s.instagram_enabled), ("스레드", self.threads, self.s.threads_enabled)]
        for name, client, enabled in clients:
            if not enabled:
                continue
            try:
                days = (await asyncio.to_thread(client.refresh_token) or 0) // 86400
                log.info("%s token refreshed, valid %s days", name, days)
            except (InstagramError, ThreadsError) as e:
                log.warning("%s token refresh failed: %s", name, e)
                for uid in self.s.allowed_user_ids:
                    await context.bot.send_message(
                        uid, f"⚠️ {name} 토큰 갱신 실패: {e}\n토큰이 만료되면 새로 발급해 .env에 넣어야 합니다.")

    # ---------- 조립 ----------
    def build(self) -> Application:
        app = Application.builder().token(self.s.telegram_token).concurrent_updates(True).build()
        allowed = filters.User(user_id=self.s.allowed_user_ids)
        app.add_handler(CommandHandler("myid", cmd_myid))  # ID 확인은 누구나 가능
        app.add_handler(CommandHandler(["start", "help"], self.cmd_help, filters=allowed))
        app.add_handler(CommandHandler("status", self.cmd_status, filters=allowed))
        app.add_handler(MessageHandler(allowed & (filters.PHOTO | filters.Document.IMAGE), self.on_image))
        app.add_handler(MessageHandler(allowed & filters.TEXT & ~filters.COMMAND, self.on_text))
        app.add_handler(CallbackQueryHandler(self.on_button))  # 버튼은 on_button에서 사용자 확인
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
    log.info("봇 시작%s — 텔레그램에서 /help 를 보내 보세요.", " (🧪 테스트 모드: 게시 안 함)" if s.dry_run else "")
    bot.build().run_polling(allowed_updates=Update.ALL_TYPES)
