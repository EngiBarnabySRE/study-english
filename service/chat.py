"""Card controls for private Telegram conversations, independent of HTTPS."""
import html
import re
import secrets

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from .cards import Conflict


class Pairing:
    """Local-only enrollment. Each in-memory code admits exactly one Telegram ID."""
    def __init__(self, db, slots=2):
        self.db = db
        db.execute("create table if not exists paired(uid integer primary key)")
        used = db.execute("select count(*) from paired").fetchone()[0]
        self.codes = [secrets.token_urlsafe(24) for _ in range(max(0, slots-used))]

    def allowed(self, uid):
        return self.db.execute("select 1 from paired where uid=?", (uid,)).fetchone() is not None

    def accept(self, uid, code):
        if not code or self.allowed(uid) or code not in self.codes:
            return False
        self.db.execute("insert into paired values (?)", (uid,))
        self.codes.remove(code)
        return True


def display(field):
    # Telegram's HTML parser has a smaller tag set than a browser.
    text = re.sub(r"<br\s*/?>", "\n", field, flags=re.I)
    return re.sub(r"</?(?:sup|sub)>", "", text)


def label(value):
    clean = value.replace("\u2068", "").replace("\u2069", "")
    for suffix, unit in (("mo", "мес"), ("s", "с"), ("m", "мин"), ("h", "ч"), ("d", "дн"), ("y", "г")):
        if clean.endswith(suffix):
            return clean[:-len(suffix)] + " " + unit
    return clean


def render(state, face="front"):
    version = state["version"]
    card = state["card"]
    keys = []

    def button(text, action):
        return InlineKeyboardButton(text=text, callback_data=f"v:{version}:{action}")

    new, learning, review = state["counts"]
    message = f"Новые  {new}   ·   В работе  {learning}   ·   Повторить  {review}\n\n"
    if state.get("active","all") != "all":
        kind = "Повторение · вся колода" if card and card.get("review") else "Новые · " + html.escape(state["deck"])
        message = "<b>"+kind+"</b>\n"+message
    if card:
        message += display(card["front"])
        if face == "front":
            keys.append([button("Показать ответ", "full")])
        else:
            short, _, details = card["back"].partition("<br><br>")
            message += "\n\n" + display(short)
            if details:
                if face == "full":
                    message += "\n\n" + display(details)
                keys.append([button("Свернуть" if face == "full" else "Разбор и примеры",
                                    "show" if face == "full" else "full")])
            ratings = [button(f"{name} · {label(interval)}", str(i+1))
                       for i, (name, interval) in enumerate(zip(
                           ("Снова", "Трудно", "Хорошо", "Легко"), card["intervals"]))]
            keys.extend([ratings[:2], ratings[2:]])
    else:
        options = state.get("extra_options")
        if state.get("active", "all") != "all":
            message += ("Сейчас повторений нет. Дневной лимит новых карточек достигнут. " if options else
                        "Сейчас повторений нет. В этом наборе нет доступных новых слов или исчерпан дневной лимит. ")
            message += "Выбрать другой набор можно через /sets.\n"
        else:
            message += "Сейчас всё повторено. "
        message += "Ответов сегодня — " + str(state["week"][-1]["reviews"])
        if options:
            message += "\n\nВзять ещё новых карточек на сегодня? Завтра вернётся обычный лимит."
            keys.append([button(f"+{n}", f"extra:{n}") for n in options])
        keys.append([button("Проверить очередь", "refresh")])
    if state["undo"]:
        keys.append([button("Отменить оценку", "undo")])
    if len(message) > 3900:
        message = html.escape(html.unescape(re.sub("<[^>]+>", "", message))[:3400] + "…")
    return {"text": message, "parse_mode":"HTML",
            "reply_markup": InlineKeyboardMarkup(inline_keyboard=keys)}


async def click(store, uid, data):
    _, version, action = data.split(":", 2)
    state = await store.call(uid, "view")
    if state["version"] != version:
        raise Conflict
    if action in {"1", "2", "3", "4"}:
        return render(await store.call(uid, "grade", version, int(action)))
    if action == "undo":
        return render(await store.call(uid, "undo", version), "full")
    if action.startswith("extra:") and not state["card"]:
        for n in state.get("extra_options", ()):
            if action == f"extra:{n}":
                return render(await store.call(uid, "extra", version, n))
        raise Conflict
    if action not in {"show", "full", "refresh"}:
        raise Conflict
    return render(state, "front" if action == "refresh" else action)
