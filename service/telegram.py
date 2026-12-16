import asyncio
import logging
import re
import sqlite3
from datetime import datetime

from aiogram import Bot, Dispatcher, F
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError
from aiogram.types import (
    BufferedInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    MenuButtonWebApp,
    WebAppInfo,
)

log = logging.getLogger(__name__)


async def serve_bot(cfg, store):
    bot = Bot(cfg.token)
    dp = Dispatcher()
    db = sqlite3.connect(cfg.root / "reminders.sqlite", isolation_level=None)
    db.execute("create table if not exists reminders (uid integer primary key, at_time text, last_day text)")
    link = WebAppInfo(url=cfg.url)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Открыть карточки", web_app=link)]
    ])

    @dp.message(F.chat.type == "private", F.text)
    async def command(message):
        if not message.from_user:
            return
        uid = message.from_user.id
        cmd, _, value = message.text.strip().partition(" ")
        if cmd == "/id" or uid not in cfg.users:
            await message.answer(f"Твой Telegram ID — {uid}. Для доступа он должен быть в списке участников.")
            return
        if cmd == "/export":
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
                if uid not in cfg.users:
                    continue
                db.execute("update reminders set last_day=? where uid=?", (today, uid))
                try:
                    await bot.send_message(uid, "Есть минутка на английский?", reply_markup=kb)
                except TelegramForbiddenError:
                    db.execute("delete from reminders where uid=?", (uid,))
                except TelegramAPIError:
                    log.warning("Reminder could not be delivered")
            await asyncio.sleep(25)

    timer = None
    try:
        await bot.set_chat_menu_button(menu_button=MenuButtonWebApp(text="Репетитор", web_app=link))
        timer = asyncio.create_task(reminders())
        await dp.start_polling(bot, handle_signals=False, close_bot_session=False)
    finally:
        if timer:
            timer.cancel()
            await asyncio.gather(timer, return_exceptions=True)
        db.close()
        await bot.session.close()
