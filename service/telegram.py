import asyncio
import logging
import re
import sqlite3
from datetime import datetime

from aiogram import Bot, Dispatcher, F
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError, TelegramBadRequest
from aiogram.types import (
    BufferedInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    MenuButtonWebApp,
    MenuButtonCommands,
    WebAppInfo,
)
from .cards import Conflict
from .chat import Pairing, click, render

log = logging.getLogger(__name__)


async def serve_bot(cfg, store, *, local_username=None, pairing=None, ready=None):
    bot = Bot(cfg.token)
    dp = Dispatcher()
    db = sqlite3.connect(cfg.root / "reminders.sqlite", isolation_level=None)
    db.execute("create table if not exists reminders (uid integer primary key, at_time text, last_day text)")
    link = WebAppInfo(url=cfg.url) if cfg.url else None
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Открыть карточки", web_app=link)]
    ]) if link else None
    if local_username:
        pairing = Pairing(db)

    def allowed(uid):
        return uid in cfg.users or bool(pairing and pairing.allowed(uid))

    @dp.callback_query(F.data.startswith("v:"))
    async def on_card(query):
        uid = query.from_user.id
        if not allowed(uid) or not query.message or query.message.chat.id != uid:
            await query.answer("Нет доступа.")
            return
        try:
            update = await click(store, uid, query.data)
        except (Conflict, ValueError):
            await query.answer("Открой текущую карточку через /study.")
            return
        await query.answer()
        try:
            await query.message.edit_text(**update)
        except TelegramBadRequest as error:
            if "message is not modified" not in str(error):
                await query.message.answer("Открой заново через /study.")

    @dp.message(F.chat.type == "private", F.text)
    async def command(message):
        if not message.from_user:
            return
        uid = message.from_user.id
        cmd, _, value = message.text.strip().partition(" ")
        if cmd == "/start" and pairing:
            pairing.accept(uid, value.strip())
        if cmd == "/id" or not allowed(uid):
            if pairing and not allowed(uid):
                await message.answer("Для первого входа открой личную ссылку-приглашение и нажми «Запустить».")
                return
            await message.answer(f"Твой Telegram ID — {uid}. Для доступа он должен быть в списке участников.")
            return
        if cmd == "/study" or (not link and cmd == "/start"):
            if cmd == "/start":
                await message.answer("Репетитор · Английский\n\nВспомни значение слова в предложении. "
                                     "Затем открой ответ и оцени себя. Команды — /help.")
            await message.answer(**render(await store.call(uid, "view")))
        elif cmd == "/stats":
            state = await store.call(uid, "view")
            await message.answer(f"Ответов сегодня — {state['week'][-1]['reviews']}\n"
                                 f"За 7 дней — {sum(d['reviews'] for d in state['week'])}\n"
                                 f"Знакомых карточек — {state['seen']} из {state['total']}\n"
                                 f"Лимит новых — {state['daily']}")
        elif cmd == "/limit":
            if not re.fullmatch(r"[0-9]{1,3}", value) or int(value)>100:
                await message.answer("Укажи лимит от 0 до 100. Например, /limit 5.")
                return
            state = await store.call(uid, "view")
            try:
                state = await store.call(uid, "limit", state["version"], int(value))
                await message.answer(**render(state))
            except Conflict:
                await message.answer("Очередь изменилась. Повтори команду.")
        elif cmd == "/export":
            data = await store.call(uid, "export")
            await message.answer_document(BufferedInputFile(data, filename="Vocabulary.apkg"),
                                          caption="Личная копия с историей повторений.")
        elif cmd == "/remind":
            if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
                await message.answer("Например, /remind 09:30 по времени сервера.")
                return
            db.execute("insert into reminders(uid,at_time) values(?,?) "
                       "on conflict(uid) do update set at_time=excluded.at_time", (uid, value))
            await message.answer(f"Буду напоминать в {value} по времени сервера. Отключить — /silent.")
        elif cmd == "/silent":
            db.execute("delete from reminders where uid=?", (uid,))
            await message.answer("Напоминания отключены.")
        else:
            await message.answer(
                "Репетитор · Английский\n\nОткрой карточку и вспомни значение выделенного слова.\n\n"
                "/study — заниматься в чате\n/stats — прогресс\n/limit 5 — число новых карточек в день\n"
                "/remind 09:30 — ежедневное напоминание по времени сервера\n"
                "/silent — отключить\n/export — скачать свою колоду с историей\n/id — твой ID",
                reply_markup=kb,
            )

    async def reminders():
        while True:
            now = datetime.now()
            today = now.date().isoformat()
            due = db.execute("select uid from reminders where at_time=? and last_day is not ?",
                             (now.strftime("%H:%M"), today)).fetchall()
            for (uid,) in due:
                if not allowed(uid):
                    continue
                db.execute("update reminders set last_day=? where uid=?", (today, uid))
                try:
                    await bot.send_message(uid, "Есть минутка на английский? /study", reply_markup=kb)
                except TelegramForbiddenError:
                    db.execute("delete from reminders where uid=?", (uid,))
                except TelegramAPIError:
                    log.warning("Reminder could not be delivered")
            await asyncio.sleep(25)

    timer = None
    try:
        if local_username:
            info = await bot.get_me()
            if (info.username or "").lower() != local_username.lower():
                raise RuntimeError("Unexpected bot account")
            if (await bot.get_webhook_info()).url:
                raise RuntimeError("An existing webhook is configured")
            await bot.set_chat_menu_button(menu_button=MenuButtonCommands())
            print(f"\nБот @{info.username} готов. Не закрывай окно во время занятий.")
            if pairing.codes:
                print("Каждая ссылка даёт доступ одному человеку. Открой свою ссылку в Telegram и нажми START.")
                for index, code in enumerate(pairing.codes, 1):
                    print(f"{index}. https://t.me/{info.username}?start={code}")
            else:
                print("Оба пользователя подключены. Открой бот и отправь /study.")
        else:
            if (await bot.get_webhook_info()).url:
                raise RuntimeError("An existing webhook is configured")
            await bot.set_chat_menu_button(menu_button=MenuButtonWebApp(text="Репетитор", web_app=link))
        timer = asyncio.create_task(reminders())
        if ready is not None:
            ready.set()
        await dp.start_polling(bot, handle_signals=False, close_bot_session=False)
    finally:
        if timer:
            timer.cancel()
            await asyncio.gather(timer, return_exceptions=True)
        db.close()
        await bot.session.close()
