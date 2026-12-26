import asyncio
import logging
import re
import sqlite3
import time
from datetime import datetime
from html import escape

from aiogram import Bot, Dispatcher, F
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError, TelegramBadRequest, TelegramRetryAfter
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
from .chat import Pairing, click, known_list, render
from .devices import CODE, Expired
from .introduction import DECK, METHOD, WELCOME
from .friends import ALPHABET
from .grammar_chat import sheet_screen
from .grammar_lesson import StalePractice

log = logging.getLogger(__name__)



SECTIONS = {"levels": "Уровни", "levels_all": "Уровни", "goals": "Цели", "situations": "Ситуации", "topics": "Темы",
            "phrases": "Разговорные фразы", "phrasal": "Фразовые глаголы", "mine": "Мои наборы"}
LEVEL_CHOICES = {"levels": "Только слова", "levels_all": "С выражениями"}
PAGE_SIZE = 7
WEEKLY_BATCH = 4
MAIN_APP_REFRESH = 90
PACE_PRESETS = {"calm": ("Спокойный", 3), "standard": ("Стандартный", 5), "intensive": ("Интенсивный", 10)}
PACE_HELP = "\n".join(
    f"<code>/pace {key}</code> — {title.lower()}, {number} в день"
    for key, (title, number) in PACE_PRESETS.items()
) + (
    "\n<code>/limit 7</code> — свой лимит от 0 до 100"
    "\n<code>/limit 0</code> — только повторения"
    "\n\n<code>/pace auto</code> — включить автооптимизацию FSRS"
    "\n<code>/pace manual</code> — отключить подбор и сохранить текущие параметры"
)


def pace_summary(state):
    pace = state["pace"]
    mode = PACE_PRESETS[pace["mode"]][0] if pace["mode"] != "custom" else "Свой"
    accuracy = pace["accuracy"]
    result = f"Удалось вспомнить — {accuracy:g}%" if accuracy is not None else "Для оценки точности пока мало данных."
    auto = "включена" if pace["auto"] else "выключена"
    params = "личные" if pace["personal"] else "стандартные"
    last = f"\nПоследняя проверка — {escape(pace['last'][:10])}" if pace["last"] else ""
    progress = (f"\nДля подбора параметров — {pace['progress']} из {pace['threshold']}"
                if pace["auto"] and pace["threshold"] > 0 else "")
    advice = ("Лимит можно оставить прежним."
              if pace["suggested"] == state["daily"] else
              f"Если хочешь применить совет, отправь <code>/limit {pace['suggested']}</code>.")
    return (
        f"<b>Твой темп · {mode}</b>\nНовых карточек в день — {state['daily']}\n"
        f"Повторений за 14 дней — {pace['reviews']}. {result}\n"
        f"К повторению — {pace['due']}, из них просрочено — {pace['overdue']}\n\n"
        f"<b>Совет</b>\n{escape(pace['reason'])}\n{advice}\n\n"
        f"<b>FSRS · цель {pace['retention']:g}%</b>\n"
        f"Параметры {params}. Автооптимизация {auto}.\n"
        f"{escape(pace['status'])}{progress}{last}\n"
        "Интервалы зависят от твоих ответов. Дневной лимит меняешь только ты.\n\n"
        "<b>Команды</b>\n" + PACE_HELP + "\n\n/study — перейти к карточкам"
    )


async def pace_command(store, uid, value):
    action = value.strip().lower()
    if action and action not in PACE_PRESETS and action not in ("auto", "manual"):
        return "Выбери одну команду. Посмотреть свой темп можно через /pace.\n\n" + PACE_HELP
    state = await store.call(uid, "view")
    if action:
        pace = state["pace"]
        if action in PACE_PRESETS:
            mode, number, auto = action, PACE_PRESETS[action][1], pace["auto"]
        else:
            mode, number, auto = pace["mode"], state["daily"], action == "auto"
        try:
            state = await store.call(uid, "set_pace", state["version"], mode, number, auto)
        except Conflict:
            return "За это время настройки или очередь изменились. Проверь /pace и повтори команду."
        return "Настройки сохранены.\n\n" + pace_summary(state)
    return pace_summary(state)


def init_weekly(db):
    db.executescript("""
        create table if not exists weekly (
            uid integer primary key, enabled integer not null, last_day text not null default '');
        create index if not exists weekly_pending on weekly(last_day,uid) where enabled=1;
    """)


def subscribe(db, uid, enabled):
    # Preserve the claim if the learner switches off and on again on Sunday.
    if enabled:
        db.execute("""insert into weekly(uid,enabled) values(?,1)
                      on conflict(uid) do update set enabled=1""", (uid,))
    else:
        db.execute("update weekly set enabled=0 where uid=?", (uid,))


def subscribed(db, uid):
    return bool(db.execute("select 1 from weekly where uid=? and enabled=1", (uid,)).fetchone())


def has_profile(root, uid):
    return (root / "profiles" / str(uid) / "vocabulary" / "collection.anki2").is_file()


async def weekly_batch(bot, store, db, root, allowed, clock=None):
    """Claim each Sunday at most once. Never retry an ambiguous Telegram timeout."""
    clock = clock or datetime.now
    now = clock()
    if now.weekday() != 6 or now.hour < 18:
        return 0
    day = now.date().isoformat()
    rows = db.execute("""select uid from weekly where enabled=1 and last_day<?
                         order by last_day,uid limit ?""", (day, WEEKLY_BATCH)).fetchall()
    for uid, in rows:
        if clock().date() != now.date():
            break
        # This connection uses autocommit. A restart or a second worker cannot
        # send the same report again after a completed or interrupted request.
        claim = db.execute("update weekly set last_day=? where uid=? and enabled=1 and last_day<?",
                           (day, uid, day))
        if not claim.rowcount or not allowed(uid) or not has_profile(root, uid):
            continue
        try:
            report = await store.call(uid, "report")
        except Exception as exc:
            log.warning("Weekly profile unavailable (%s)", type(exc).__name__)
            continue
        # A learner can opt out while the profile is being opened.
        if clock().date() != now.date() or not allowed(uid) or not subscribed(db, uid):
            continue
        try:
            await bot.send_message(uid, report, parse_mode=None,
                                   link_preview_options=LinkPreviewOptions(is_disabled=True))
        except TelegramForbiddenError:
            subscribe(db, uid, False)
        except TelegramRetryAfter:
            # Telegram explicitly rejected this request. Defer it to the next batch.
            db.execute("update weekly set last_day='' where uid=?", (uid,))
            raise
        except (TelegramAPIError, TimeoutError, OSError):
            log.warning("Weekly report delivery unconfirmed")
    return len(rows)


def set_button(state, text, action):
    data = f"s:{state['version']}:{action}"
    if len(data.encode()) > 64:
        raise ValueError("Слишком длинный ключ набора.")
    return InlineKeyboardButton(text=text, callback_data=data)


def choice(state):
    text = ("Что будем учить?\n\n"
            "Основная колода — слова на разные темы без новых фразовых глаголов.\n"
            "В наборах можно выбрать тему или уровень от A1 до C2. На каждом уровне можно добавить фразовые глаголы и мини-диалоги.\n"
            "В обоих случаях повторяем все начатые карточки по расписанию.\n\n"
            "Изменить выбор можно через /sets. Прогресс сохранится.")
    if not state["needs_choice"]:
        active = "Основная колода" if state["active"] == "all" else state["deck"]
        text = f"Сейчас выбрано «{active}».\n\n" + text
    return {"text": text, "parse_mode": None, "reply_markup": InlineKeyboardMarkup(inline_keyboard=[
        [set_button(state, "Основная колода", "all")],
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
        return {"text": "Пока нет наборов со словами. Можно начать с основной колоды.",
                "reply_markup": InlineKeyboardMarkup(inline_keyboard=[
                    [set_button(state, "Основная колода", "all")]])}
    # Both variants share a single category tab. The switch changes the listing,
    # not the active set, until a learner picks a specific level.
    both = all(sections[key] for key in LEVEL_CHOICES)
    level_tab = "levels_all" if state["active"].startswith("mix_") else "levels"
    if section in LEVEL_CHOICES:
        level_tab = section
    tabs = [k for k in available if not both or k not in LEVEL_CHOICES or k == level_tab]
    section = section or tabs[0]
    if section not in available or page < 0 or page * PAGE_SIZE >= len(sections[section]):
        raise Conflict
    items = sections[section]
    pages = (len(items) + PAGE_SIZE - 1) // PAGE_SIZE
    rows = []
    if len(tabs) > 1:
        for i in range(0, len(tabs), 2):
            rows.append([set_button(state, ("✓ " if key == section else "") + SECTIONS[key],
                                    f"@{key}:0") for key in tabs[i:i+2]])
    if both and section in LEVEL_CHOICES:
        rows.append([set_button(state, ("✓ " if key == section else "") + label,
                                f"@{key}:0") for key, label in LEVEL_CHOICES.items()])
    for item in items[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]:
        mark = "✓ " if not state["needs_choice"] and item["key"] == state["active"] else ""
        rows.append([set_button(state, f"{mark}{item['name']} · {item['count']}", item["key"])])
    if pages > 1:
        rows.append([set_button(state, title, f"@{section}:{target}")
                     for target, title in [(page-1, "← Назад"), (page+1, "Дальше →")]
                     if 0 <= target < pages])
    rows.append([set_button(state, "К выбору режима", "?")])
    title = SECTIONS[section] + (f" · {page+1} из {pages}" if pages > 1 else "")
    if section in LEVEL_CHOICES:
        title += ("\nВключены фразовые глаголы и мини-диалоги." if section == "levels_all" else
                  "\nЗдесь слова без фразовых глаголов и мини-диалогов.")
        title += ("\nУровень примерный и зависит от значения в примере. "
                  "Ориентиры — CEFR-J 1.5 (Yukio Tono, TUFS) и Octanove Labs (CC BY-SA 4.0).")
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


def friends_button(link, text, *, code=None):
    # Only the invited learner's preview needs the code, kept in the fragment.
    fragment = "friend=" + code if code else "friends=1"
    target = WebAppInfo(url=link.url.partition("#")[0] + "#" + fragment)
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=text, web_app=target)]])


def app_question(devices, code):
    """The learner opened the bot from the app. The number on the phone proves that it is their own phone."""
    try:
        numbers = devices.ask(code)
    except Expired as error:
        return {"text": str(error), "parse_mode": None}
    buttons = [InlineKeyboardButton(text=str(n), callback_data=f"app:{code}:{n}") for n in numbers]
    return {"text": "Вход в приложение EngiTutor для Android.\n\nКакое число сейчас на экране твоего телефона?\n\n"
                    "Если эту ссылку или число прислал кто-то другой, нажми «Это не я»: "
                    "иначе он получит доступ к твоим занятиям.", "parse_mode": None,
            "reply_markup": InlineKeyboardMarkup(inline_keyboard=[
                buttons[:3], buttons[3:], [InlineKeyboardButton(text="Это не я", callback_data=f"app:{code}:0")]])}


def app_answer(devices, uid, data):
    _, code, number = data.split(":", 2)
    try:
        confirmed = devices.confirm(code, uid, int(number))
    except Expired as error:
        return str(error)
    if not confirmed:
        return ("Вход отменён. Доступа к твоим занятиям никто не получил." if number == "0" else
                "Число не совпало, вход отменён. Нажми «Войти» в приложении ещё раз.")
    return ("Готово, телефон подключён. Вернись в приложение.\n\n"
            "Прогресс общий: занимайся здесь или в приложении. Отключить телефоны можно командой /devices.")


async def friend_notifications(bot, store, link, allowed):
    """Best effort only. Opening the inbox never acts on a request."""
    queue = store.friend_requests
    button = friends_button(link, "Посмотреть запрос")
    while True:
        event = await queue.get()
        try:
            uid, ref = event
            if type(uid) is not int or uid <= 0 or not isinstance(ref, str) or not ref or not allowed(uid):
                continue
            # The guest may have withdrawn the request while it was queued.
            if not any(item["ref"] == ref for item in (await store.call(uid, "friends"))["incoming"]):
                continue
            if not allowed(uid):
                continue
            await bot.send_message(
                uid, "У тебя новый запрос в друзья. Проверь псевдоним в приложении и реши, принять запрос или отклонить.",
                parse_mode=None, reply_markup=button,
            )
        except Exception:
            # Transport errors may include the target chat or request body.
            log.warning("Friend request notification unavailable")
        finally:
            queue.task_done()


async def watch_main_app(bot, store):
    """Check the live BotFather setting rather than aiogram's cached bot.me()."""
    try:
        store.main_app_enabled = False
        store.bot_name = None
    except (AttributeError, TypeError):
        return
    try:
        while True:
            try:
                info = await bot.get_me()
                store.bot_name = info.username
                store.main_app_enabled = (info.is_bot is True and info.id == bot.id
                                          and getattr(info, "has_main_web_app", None) is True)
            except Exception:
                store.main_app_enabled = False
                log.warning("Main Web App status unavailable")
            await asyncio.sleep(MAIN_APP_REFRESH)
    finally:
        store.main_app_enabled = False


async def serve_bot(cfg, store, *, local_username=None, pairing=None, ready=None, feedback=None, devices=None):
    bot = Bot(cfg.token)
    dp = Dispatcher()
    db = sqlite3.connect(cfg.root / "reminders.sqlite", isolation_level=None)
    db.execute("create table if not exists reminders (uid integer primary key, at_time text, last_day text)")
    init_weekly(db)
    link = WebAppInfo(url=cfg.url) if cfg.url else None
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Открыть «Сегодня»", web_app=link)]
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
            update = await sheet_screen(store, uid, query.data)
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
            await query.answer("Открой выбор заново через /sets." if selecting else
                               "Открой текущую карточку через /study или список знакомых слов через /known.")
            return
        await query.answer()
        try:
            await query.message.edit_text(**update)
        except TelegramBadRequest as error:
            if "message is not modified" not in str(error):
                await query.message.answer("Открой заново через /study.")

    @dp.callback_query(F.data.startswith("app:"))
    async def on_app(query):
        uid = query.from_user.id
        if (devices is None or not allowed(uid) or not query.message or query.message.chat.type != "private"
                or query.message.chat.id != uid):
            await query.answer("Нет доступа.")
            return
        await query.answer()
        # The question goes away together with its buttons.
        await query.message.edit_text(await asyncio.to_thread(app_answer, devices, uid, query.data), parse_mode=None)

    @dp.message(F.chat.type == "private", F.text)
    async def command(message):
        try:
            await handle(message)
        except StorageFull:
            await message.answer("Сейчас не удалось создать профиль. Попробуй позже или напиши /feedback.")

    async def handle(message):
        if not message.from_user or message.chat.id != message.from_user.id:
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
        if link and cmd == "/start" and re.fullmatch(rf"friend_[{ALPHABET}]{{16}}", value):
            await message.answer(
                "Тебя приглашают заниматься английским вместе. Открой приглашение и проверь псевдоним друга. "
                "Если всё верно, выбери, чем делиться, и отправь запрос.\n\n"
                "После подтверждения вы сможете сравнить итоги за последние 7 дней. "
                "Все периоды доступны, только если вы оба выберете этот вариант.",
                reply_markup=friends_button(link, "Открыть приглашение", code=value[7:]),
            )
            return
        if devices is not None and cmd == "/start" and value.startswith("app_") and CODE.fullmatch(value[4:]):
            await message.answer(**await asyncio.to_thread(app_question, devices, value[4:]))
            return
        if devices is not None and cmd == "/devices":
            if value.strip().lower() == "off":
                await asyncio.to_thread(devices.forget, uid)
                await message.answer("Все телефоны отключены. Чтобы войти снова, открой приложение.")
                return
            count = await asyncio.to_thread(devices.count, uid)
            await message.answer((f"Подключено телефонов: {count}.\nОтключить все: /devices off" if count else
                                  "Телефоны не подключены. Войти можно из приложения для Android."), parse_mode=None)
            return
        if link and cmd == "/friends":
            await message.answer(
                "В разделе «Друзья» можно пригласить друга, ответить на запрос или посмотреть общие результаты. "
                "Каждый выбирает, чем делиться. Обмен можно прекратить в любой момент.",
                reply_markup=friends_button(link, "Открыть раздел «Друзья»"),
            )
            return
        if cfg.public and (cmd == "/about" or (cmd == "/start" and link)):
            await message.answer(WELCOME.format(daily=cfg.daily) + "\n\n"
                                 "/study — заниматься в чате\n/pace — выбрать темп\n/feedback — написать автору",
                                 parse_mode="HTML", reply_markup=welcome_kb)
            return
        if cmd == "/week":
            if not has_profile(cfg.root, uid):
                await message.answer("Для первого отчёта начни занятие через /study.", reply_markup=kb)
                return
            try:
                report = await store.call(uid, "report")
            except Exception as exc:
                log.warning("Weekly profile unavailable (%s)", type(exc).__name__)
                await message.answer("Пока не удалось загрузить отчёт. Попробуй /week чуть позже.")
                return
            if not subscribed(db, uid):
                report = report.removesuffix(" Отключить отчёты — /weekly off.")
                report += "\n\nЭто разовый отчёт. Чтобы получать его по воскресеньям, отправь /weekly on."
            await message.answer(report, parse_mode=None, reply_markup=kb)
        elif cmd == "/weekly":
            setting = value.strip().lower()
            if setting == "on":
                subscribe(db, uid, True)
                await message.answer("Отчёты включены. По воскресеньям после 18:00 по времени сервера "
                                     "пришлю итоги за семь дней. Отключить — /weekly off.")
            elif setting == "off":
                subscribe(db, uid, False)
                await message.answer("Еженедельные отчёты отключены. Разовый отчёт доступен по /week.")
            else:
                await message.answer(("Отчёты включены." if subscribed(db, uid) else "Отчёты выключены.") +
                                     " Расписание — по воскресеньям после 18:00 по времени сервера.\n"
                                     "/weekly on — включить\n/weekly off — выключить\n/week — получить один отчёт")
        elif cmd == "/grammar":
            await message.answer(**await sheet_screen(store, uid))
        elif cmd in ("/study", "/sets") or (not link and cmd == "/start"):
            if cmd == "/start":
                await message.answer("Репетитор · Английский\n\nВспомни значение слова в предложении. "
                                     "Затем открой ответ и оцени себя. Команды — /help.")
            state = await store.call(uid, "view")
            await message.answer(**(choice(state) if cmd == "/sets" or state["needs_choice"] else render(state)))
        elif cmd == "/known":
            await message.answer(**await known_list(store, uid))
        elif cmd == "/stats":
            state = await store.call(uid, "view")
            await message.answer(f"Ответов сегодня — {state['week'][-1]['reviews']}\n"
                                 f"За 7 дней — {sum(d['reviews'] for d in state['week'])}\n"
                                 f"Начато карточек — {state['seen']} из {state['total']}\n"
                                 f"Уже знаю — {state.get('known_count', 0)} · /known\n"
                                 f"Лимит новых — {state['daily']}")
        elif cmd == "/pace":
            await message.answer(await pace_command(store, uid, value), parse_mode="HTML")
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
                "Репетитор · Английский\n\n"
                + ("В «Сегодня» собраны план, тексты, диалоги, пять режимов тренировки слов и дневник ошибок.\n\n"
                   "/friends — пригласить друга или посмотреть запросы\n"
                   if link else "") +
                "/study — заниматься в чате\n/sets — выбрать набор или основную колоду\n"
                "/known — список «Уже знаю» и возврат карточек в обучение\n"
                "/grammar — шпаргалки по грамматике\n"
                "/stats — прогресс по карточкам\n/week — итоги семи дней\n"
                "/weekly on — получать отчёты по воскресеньям\n/weekly off — отключить отчёты\n"
                "/pace — темп, совет по нагрузке и автооптимизация FSRS\n"
                "/limit 5 — число новых карточек в день от 0 до 100\n"
                "/remind 09:30 — ежедневное напоминание по времени сервера\n"
                "/silent — отключить ежедневное напоминание\n/export — скачать свою колоду с историей\n/id — твой ID"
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

    async def weekly_reports():
        while True:
            try:
                count = await weekly_batch(bot, store, db, cfg.root, allowed)
                delay = 5 if count == WEEKLY_BATCH else 60
            except TelegramRetryAfter as exc:
                delay = max(exc.retry_after, 5)
            except (sqlite3.Error, OSError):
                log.warning("Weekly report queue unavailable")
                delay = 60
            await asyncio.sleep(delay)

    timer = None
    delivery = None
    weekly_timer = None
    friend_task = None
    main_app_task = None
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
            menu = MenuButtonWebApp(text="Сегодня", web_app=link) if link else MenuButtonCommands()
            await bot.set_chat_menu_button(menu_button=menu)
        commands = [
            ("start", "Открыть «Сегодня»" if link else "Начать занятие"),
            ("study", "Заниматься в чате"), ("sets", "Выбрать набор или основную колоду"),
            ("known", "Уже знаю · вернуть карточки в обучение"),
            ("grammar", "Шпаргалки по грамматике"), ("stats", "Прогресс по карточкам"),
            ("pace", "Темп, совет по нагрузке и автооптимизация FSRS"),
            ("limit", "Лимит новых карточек в день"),
            ("week", "Отчёт за семь дней"), ("weekly", "Настроить воскресные отчёты"),
        ]
        if link:
            commands.append(("friends", "Друзья, приглашения и запросы"))
        if feedback:
            commands.extend([("about", "Как устроены занятия"), ("feedback", "Написать автору")])
            delivery = asyncio.create_task(forward())
        if devices is not None:
            commands.append(("devices", "Телефоны с приложением"))
        commands.extend([("export", "Скачать свою колоду"), ("help", "Все команды")])
        await bot.set_my_commands(commands=[BotCommand(command=cmd, description=title) for cmd, title in commands])
        timer = asyncio.create_task(reminders())
        weekly_timer = asyncio.create_task(weekly_reports())
        if link and isinstance(getattr(store, "friend_requests", None), asyncio.Queue):
            friend_task = asyncio.create_task(friend_notifications(bot, store, link, allowed))
        if link and cfg.public and store is not None:
            main_app_task = asyncio.create_task(watch_main_app(bot, store))
        elif devices is not None and store is not None:
            store.bot_name = (await bot.get_me()).username
        if ready is not None:
            ready.set()
        await dp.start_polling(bot, handle_signals=False, close_bot_session=False,
                               tasks_concurrency_limit=24)
    finally:
        if main_app_task:
            main_app_task.cancel()
            await asyncio.gather(main_app_task, return_exceptions=True)
        if friend_task:
            friend_task.cancel()
            await asyncio.gather(friend_task, return_exceptions=True)
        if weekly_timer:
            weekly_timer.cancel()
            await asyncio.gather(weekly_timer, return_exceptions=True)
        if delivery:
            delivery.cancel()
            await asyncio.gather(delivery, return_exceptions=True)
        if timer:
            timer.cancel()
            await asyncio.gather(timer, return_exceptions=True)
        db.close()
        await bot.session.close()
