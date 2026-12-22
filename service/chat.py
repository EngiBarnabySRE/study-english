"""Card controls for private Telegram conversations, independent of HTTPS."""
import html
import re
import secrets

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from .cards import Conflict

KNOWN_PAGE = 6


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


def _button(version, text, action):
    data = f"v:{version}:{action}"
    if len(data.encode()) > 64:
        raise Conflict
    return InlineKeyboardButton(text=text, callback_data=data)


def _clip(value, size):
    text = " ".join(value.split())
    return text if len(text) <= size else text[:size-1] + "…"


async def known_list(store, uid, page=0, *, version=None, restored=False):
    offset = page * KNOWN_PAGE
    listing = await store.call(uid, "browse", "known", "", offset)
    if version is not None and listing["version"] != version:
        raise Conflict
    version, total = listing["version"], listing["total"]
    if page < 0 or (page and offset >= total):
        raise Conflict
    lines = [f"Уже знаю · {total}"]
    if restored:
        lines.append("Карточка вернулась в обучение. Для неё действуют выбранный набор и дневной лимит.")
    if not total:
        lines.append("Список пуст. На новой карточке нажми «Уже знаю», если уверен в значении слова в этом примере.")
    else:
        lines.append("Эти карточки не расходуют лимит и не приходят на повторение. Нажми на слово, чтобы вернуть его в обучение.")
    rows = []
    for i, item in enumerate(listing["results"][:KNOWN_PAGE]):
        number = offset + i + 1
        word = _clip(item["word"], 70)
        lines.append(f"{number}. {word} — {_clip(item['meaning'], 110)}\n{_clip(item['front'], 130)}")
        if i % 2 == 0:
            rows.append([])
        rows[-1].append(_button(version, f"↩ {number}. {_clip(word, 15)}", f"r:{page}:{item['id']}"))
    pages = (total + KNOWN_PAGE - 1) // KNOWN_PAGE
    if pages > 1:
        lines[0] += f" · {page + 1} из {pages}"
        rows.append([_button(version, title, f"k:{target}") for title, target in
                     (("← Назад", page-1), ("Дальше →", page+1)) if 0 <= target < pages])
    if total or restored:
        rows.append([_button(version, "К карточкам", "study")])
    else:
        lines.append("Открыть карточки — /study.")
    return {"text": "\n\n".join(lines), "parse_mode": None,
            "reply_markup": InlineKeyboardMarkup(inline_keyboard=rows) if rows else None}


def render(state, face="front"):
    version = state["version"]
    card = state["card"]
    keys = []

    def button(text, action):
        return _button(version, text, action)

    new, learning, review = state["counts"]
    message = f"Новые  {new}   ·   В работе  {learning}   ·   Повторить  {review}\n\n"
    if state.get("active","all") != "all":
        kind = "Повторение · вся колода" if card and card.get("review") else "Новые · " + html.escape(state["deck"])
        message = "<b>"+kind+"</b>\n"+message
    if card:
        message += display(card["front"])
        can_mark = card.get("review") is False and "known_count" in state
        if face == "front":
            keys.append([button("Показать ответ", "full")])
            if can_mark:
                keys[-1].append(button("Уже знаю", "known"))
                if not state["known_count"]:
                    message += "\n\n«Уже знаю» сохранит дневной лимит и уберёт слово из повторений."
                elif state["known_count"] >= 3 and state.get("start", "") is None:
                    message += ("\n\nМного знакомых слов? В приложении можно пропустить сразу целый уровень: "
                                "«Настройки» → «Начальный уровень».")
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
            if can_mark:
                keys.append([button("Уже знаю", "known")])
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
    if previous := state.get("known_undo"):
        word = html.escape(_clip(previous["word"], 70))
        message += f"\n\n«{word}» в списке «Уже знаю». Лимит сохранён. Список — /known."
        keys.append([button("Отменить отметку", "unmark")])
    elif state["undo"]:
        keys.append([button("Отменить оценку", "undo")])
    if len(message) > 3900:
        message = html.escape(html.unescape(re.sub("<[^>]+>", "", message))[:3400] + "…")
    return {"text": message, "parse_mode":"HTML",
            "reply_markup": InlineKeyboardMarkup(inline_keyboard=keys)}


async def click(store, uid, data):
    _, version, action = data.split(":", 2)
    # Paging and restoring from /known never need to draw a study card first.
    if match := re.fullmatch(r"k:([0-9]{1,6})", action):
        return await known_list(store, uid, int(match[1]), version=version)
    if match := re.fullmatch(r"r:([0-9]{1,6}):([1-9][0-9]{0,18})", action):
        page, cid = int(match[1]), int(match[2])
        listing = await store.call(uid, "browse", "known", "", page * KNOWN_PAGE)
        if version != listing["version"] or not any(item["id"] == cid for item in listing["results"][:KNOWN_PAGE]):
            raise Conflict
        result = await store.call(uid, "restore_known", version, cid)
        page = min(page, max(0, result["known_count"] - 1) // KNOWN_PAGE)
        return await known_list(store, uid, page, version=result["version"], restored=True)
    state = await store.call(uid, "view")
    if action == "study":
        return render(state)
    if state["version"] != version:
        raise Conflict
    if action == "known":
        if not state["card"] or state["card"].get("review") is not False or "known_count" not in state:
            raise Conflict
        return render(await store.call(uid, "mark_known", version))
    if action == "unmark":
        previous = state.get("known_undo")
        if not previous:
            raise Conflict
        return render(await store.call(uid, "restore_known", version, previous["id"]))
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
