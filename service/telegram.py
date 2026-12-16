import asyncio
import logging
import re
import sqlite3
import time
from datetime import datetime

from aiogram import Bot, Dispatcher, F
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError, TelegramBadRequest
from aiogram.types import (
    BufferedInputFile,
    BotCommand,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LinkPreviewOptions,
    MenuButtonWebApp,
    MenuButtonCommands,
    WebAppInfo,
)
from .cards import Conflict, StorageFull
from .chat import Pairing, click, render
from .introduction import DECK, METHOD, WELCOME
from .grammar import StalePractice
from .grammar_chat import practice_screen

log = logging.getLogger(__name__)

SECTIONS = {"situations": "Ситуации", "topics": "Темы", "levels": "Уровни", "goals": "Цели",
            "phrases": "Разговорные фразы", "phrasal": "Фразовые глаголы", "mine": "Мои наборы"}
PAGE_SIZE = 7


def set_button(state, text, action):
    data = f"s:{state['version']}:{action}"
    if len(data.encode()) > 64:
        raise ValueError("Слишком длинный ключ набора.")
    return InlineKeyboardButton(text=text, callback_data=data)


def choice(state):
    text = ("Что будем учить?\n\n"
            "Вся колода — слова на разные темы.\n"
            "Набор — новые слова из выбранного набора.\n"
            "В обоих случаях повторяем все знакомые слова по расписанию.\n\n"
            "Изменить выбор можно через /sets. Прогресс сохранится.")
    if not state["needs_choice"]:
        active = "Вся колода" if state["active"] == "all" else state["deck"]
        text = f"Сейчас выбрано «{active}».\n\n" + text
    return {"text": text, "parse_mode": None, "reply_markup": InlineKeyboardMarkup(inline_keyboard=[
        [set_button(state, "Вся колода", "all")],
        [set_button(state, "Выбрать набор", "@")],
    ])}


def set_list(state, groups, section=None, page=0):
    sections = {key: [] for key in SECTIONS}
    for group in groups:
        if group["key"] != "all" and group["count"]:
            key = "mine" if group["mine"] else group.get("section", "topics")
            sections[key].append(group)
    available = [key for key, items in sections.items() if items]
    if not available:
        return {"text": "Пока нет наборов со словами. Можно начать со всей колоды.",
                "reply_markup": InlineKeyboardMarkup(inline_keyboard=[
                    [set_button(state, "Вся колода", "all")]])}
    section = section or available[0]
    if section not in available or page < 0 or page * PAGE_SIZE >= len(sections[section]):
        raise Conflict
    items = sections[section]
    pages = (len(items) + PAGE_SIZE - 1) // PAGE_SIZE
    rows = []
    if len(available) > 1:
        for i in range(0, len(available), 2):
            rows.append([set_button(state, ("✓ " if key == section else "") + SECTIONS[key],
                                    f"@{key}:0") for key in available[i:i+2]])
    for item in items[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]:
        mark = "✓ " if not state["needs_choice"] and item["key"] == state["active"] else ""
        rows.append([set_button(state, f"{mark}{item['name']} · {item['count']}", item["key"])])
    if pages > 1:
        rows.append([set_button(state, title, f"@{section}:{target}")
                     for target, title in [(page-1, "← Назад"), (page+1, "Дальше →")]
                     if 0 <= target < pages])
    rows.append([set_button(state, "К выбору режима", "?")])
    title = SECTIONS[section] + (f" · {page+1} из {pages}" if pages > 1 else "")
    if section == "levels":
        title += "\nУровни примерные. Это подборки для практики, а не полный словарь уровня."
    return {"text": title + "\nНовые слова пойдут из набора, повторения — из всей колоды.",
            "reply_markup": InlineKeyboardMarkup(inline_keyboard=rows)}


async def choose_set(store, uid, data):
    _, version, action = data.split(":", 2)
    state = await store.call(uid, "view")
    if state["version"] != version:
        raise Conflict
    if action == "?":
        return choice(state)
    if action.startswith("@"):
        section, _, number = action[1:].partition(":")
        groups = (await store.call(uid, "browse"))["groups"]
        return set_list(state, groups, section, int(number or 0))
    result = await store.call(uid, "edit_set", version, "study", action)
    return render(result["state"])


async def deliver_next(bot, box):
    owner = box.owner()
    if owner is None:
        return False
    item = box.pending()
    if not item:
        return False
    ident, content = item
    await bot.send_message(owner, f"Отзыв №{ident}\n\n{content}", parse_mode=None,
                           link_preview_options=LinkPreviewOptions(is_disabled=True))
    box.delivered(ident)
    return True


async def serve_bot(cfg, store, *, local_username=None, pairing=None, ready=None, feedback=None):
    bot = Bot(cfg.token)
    dp = Dispatcher()
    db = sqlite3.connect(cfg.root / "reminders.sqlite", isolation_level=None)
    db.execute("create table if not exists reminders (uid integer primary key, at_time text, last_day text)")
    link = WebAppInfo(url=cfg.url) if cfg.url else None
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Открыть карточки", web_app=link)]
    ]) if link else None
    welcome_kb = InlineKeyboardMarkup(inline_keyboard=[
        *kb.inline_keyboard,
        [InlineKeyboardButton(text="Как повторять", callback_data="about:method"),
         InlineKeyboardButton(text="О колоде", callback_data="about:deck")],
        [InlineKeyboardButton(text="Грамматика в контексте", callback_data="g:level:A1")],
    ]) if kb else None
    if local_username:
        pairing = Pairing(db)
    composing = {}

    async def forward():
        while True:
            try:
                sent = await deliver_next(bot, feedback)
                await asyncio.sleep(2 if sent else 5)
            except (TelegramAPIError, TimeoutError, OSError):
                log.warning("Feedback delivery deferred")
                await asyncio.sleep(60)

    def allowed(uid):
        return uid in cfg.users or bool(pairing and pairing.allowed(uid))

    @dp.callback_query(F.data.in_({"about:method", "about:deck"}))
    async def more(query):
        if not query.message or query.message.chat.id != query.from_user.id or not allowed(query.from_user.id):
            await query.answer("Открой личный чат с ботом.")
            return
        await query.answer()
        await query.message.answer(METHOD if query.data == "about:method" else DECK,
                                   parse_mode="HTML", reply_markup=kb)

    @dp.callback_query(F.data.startswith("g:"))
    async def on_grammar(query):
        uid = query.from_user.id
        if (not allowed(uid) or not query.message or query.message.chat.type != "private"
                or query.message.chat.id != uid):
            await query.answer("Нет доступа.")
            return
        try:
            update = await practice_screen(store, uid, query.data)
        except (StalePractice, ValueError, StorageFull):
            await query.answer("Открой тему заново через /grammar.")
            return
        await query.answer()
        # Keep the welcome message and its mini-app button available.
        if query.message.reply_markup and any(
            btn.web_app for row in query.message.reply_markup.inline_keyboard for btn in row
        ):
            await query.message.answer(**update)
            return
        try:
            await query.message.edit_text(**update)
        except TelegramBadRequest as error:
            if "message is not modified" not in str(error):
                await query.message.answer("Открой тему заново через /grammar.")

    @dp.callback_query(F.data.startswith("v:") | F.data.startswith("s:"))
    async def on_card(query):
        uid = query.from_user.id
        if (not allowed(uid) or not query.message or query.message.chat.type != "private"
                or query.message.chat.id != uid):
            await query.answer("Нет доступа.")
            return
        selecting = query.data.startswith("s:")
        try:
            handler = choose_set if selecting else click
            update = await handler(store, uid, query.data)
        except (Conflict, ValueError):
            await query.answer("Открой выбор заново через /sets." if selecting
                               else "Открой текущую карточку через /study.")
            return
        await query.answer()
        try:
            await query.message.edit_text(**update)
        except TelegramBadRequest as error:
            if "message is not modified" not in str(error):
                await query.message.answer("Открой заново через /study.")

    @dp.message(F.chat.type == "private", F.text)
    async def command(message):
        try:
            await handle(message)
        except StorageFull:
            await message.answer("Сейчас не удалось создать профиль. Попробуй позже или напиши /feedback.")

    async def handle(message):
        if not message.from_user:
            return
        uid = message.from_user.id
        words = message.text.strip().split(maxsplit=1)
        cmd = words[0].split("@", 1)[0] if words else ""
        value = words[1] if len(words) > 1 else ""
        if cmd == "/start" and cfg.public:
            pairing.register(uid)
        elif cmd == "/start" and pairing:
            pairing.accept(uid, value.strip())
        if cfg.public and not allowed(uid):
            await message.answer("Отправь /start, чтобы создать свой профиль.")
            return
        if feedback:
            awaiting = composing.pop(uid, 0) > time.monotonic()
            if cmd == "/start" and value.startswith("owner_"):
                if feedback.activate(uid, value):
                    await message.answer("Отзывы подключены. Новые будут приходить сюда. Последние пять — /inbox.")
                elif feedback.owner() == uid:
                    await message.answer("Отзывы уже подключены к этому чату. Последние пять — /inbox.")
                else:
                    await message.answer("Ссылка недействительна. Для входа отправь /start.")
                return
            if cmd == "/inbox" and feedback.owner() == uid:
                items = feedback.recent(uid)
                if not items:
                    await message.answer("Отзывов пока нет.")
                for ident, content in items:
                    await message.answer(f"Отзыв №{ident}\n\n{content}", parse_mode=None,
                                         link_preview_options=LinkPreviewOptions(is_disabled=True))
                return
            if cmd == "/cancel":
                await message.answer("Ввод отзыва отменён.")
                return
            if cmd == "/feedback" and not value:
                composing[uid] = time.monotonic() + 300
                await message.answer("Напиши отзыв одним сообщением в течение пяти минут. "
                                     "Автору придёт только текст. Если хочешь ответ, укажи свой @username. "
                                     "До 1500 символов. Отменить — /cancel.")
                return
            if cmd == "/feedback" or (awaiting and not message.text.lstrip().startswith("/")):
                try:
                    ident = feedback.add(uid, value if cmd == "/feedback" else message.text)
                    await message.answer(f"Спасибо! Отзыв №{ident} сохранён для автора.")
                except ValueError as exc:
                    await message.answer(str(exc) + " Для новой попытки отправь /feedback.")
                return
        if cmd == "/id" or not allowed(uid):
            if pairing and not allowed(uid):
                await message.answer("Для первого входа открой личную ссылку-приглашение и нажми «Запустить».")
                return
            await message.answer(f"Твой Telegram ID — {uid}.")
            return
        if cfg.public and (cmd == "/about" or (cmd == "/start" and link)):
            await message.answer(WELCOME.format(daily=cfg.daily) + "\n\n"
                                 "/study — заниматься в чате\n/feedback — написать автору",
                                 parse_mode="HTML", reply_markup=welcome_kb)
            return
        if cmd == "/grammar":
            await message.answer(**await practice_screen(store, uid))
        elif cmd in ("/study", "/sets") or (not link and cmd == "/start"):
            if cmd == "/start":
                await message.answer("Репетитор · Английский\n\nВспомни значение слова в предложении. "
                                     "Затем открой ответ и оцени себя. Команды — /help.")
            state = await store.call(uid, "view")
            await message.answer(**(choice(state) if cmd == "/sets" or state["needs_choice"] else render(state)))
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
                await message.answer(**(choice(state) if state["needs_choice"] else render(state)))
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
                "/study — заниматься в чате\n/sets — выбрать набор или всю колоду\n"
                "/grammar — грамматика в контексте\n"
                "/stats — прогресс\n/limit 5 — число новых карточек в день\n"
                "/remind 09:30 — ежедневное напоминание по времени сервера\n"
                "/silent — отключить\n/export — скачать свою колоду с историей\n/id — твой ID"
                + ("\n/about — как устроены занятия\n/feedback — написать автору" if feedback else ""),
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
    delivery = None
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
            menu = MenuButtonWebApp(text="Репетитор", web_app=link) if link else MenuButtonCommands()
            await bot.set_chat_menu_button(menu_button=menu)
        if feedback:
            await bot.set_my_commands(commands=[
                BotCommand(command=cmd, description=title) for cmd, title in (
                    ("start", "Открыть карточки"), ("about", "Как устроены занятия"),
                    ("study", "Заниматься в чате"), ("sets", "Выбрать набор или всю колоду"),
                    ("grammar", "Грамматика в контексте"),
                    ("stats", "Моя статистика"), ("feedback", "Написать автору"),
                    ("export", "Скачать свою колоду"), ("help", "Все команды")
                )
            ])
            delivery = asyncio.create_task(forward())
        timer = asyncio.create_task(reminders())
        if ready is not None:
            ready.set()
        await dp.start_polling(bot, handle_signals=False, close_bot_session=False,
                               tasks_concurrency_limit=24)
    finally:
        if delivery:
            delivery.cancel()
            await asyncio.gather(delivery, return_exceptions=True)
        if timer:
            timer.cancel()
            await asyncio.gather(timer, return_exceptions=True)
        db.close()
        await bot.session.close()
