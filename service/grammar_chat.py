"""Small Telegram keyboard for the same grammar sessions as the Mini App."""
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from .grammar import BY_KEY, StalePractice

LEVELS = ("A1", "A2", "B1", "B2")


def button(label, data):
    return InlineKeyboardButton(text=label, callback_data="g:" + data)


def screen(text, rows):
    return {"text": text, "parse_mode": None, "reply_markup": InlineKeyboardMarkup(inline_keyboard=rows)}


async def practice_screen(store, uid, data="g:level:A1"):
    _, action, *args = data.split(":")
    if action == "level":
        level, = args
        if level not in LEVELS:
            raise StalePractice
        lessons = (await store.call(uid, "grammar"))["lessons"]
        rows = [[button(("✓ " if value == level else "") + value, "level:" + value) for value in LEVELS]]
        for lesson in lessons:
            if lesson["level"] == level:
                label = f"{lesson['title']} · {lesson['solved']}/{lesson['total']}"
                rows.append([button(label, "info:" + lesson["key"])])
        return screen("Грамматика в контексте · " + level +
                      "\n\nВыбери тему. Прочитай правило и примени его в диалоге или предложении. "
                      "После ошибки задание вернётся для ещё одной попытки.", rows)
    if not args or args[0] not in BY_KEY:
        raise StalePractice
    key = args[0]
    lesson = BY_KEY[key]
    heading = lesson["level"] + " · " + lesson["title"] + "\n\n"
    back = [button("К темам", "level:" + lesson["level"])]
    if action == "info":
        return screen(heading + lesson["rule"] + "\n\n" + lesson["example"] + "\n" + lesson["translation"]
                      + "\n\n" + lesson["contrast"] + "\n" + lesson["contrastTranslation"] + "\n\n" + lesson["check"],
                      [[button("К практике", "start:" + key)], back])
    if action not in ("start", "answer", "next") or len(args) != {"start": 1, "answer": 3, "next": 2}[action]:
        raise StalePractice
    state = await store.call(uid, "grammar", action, key, args[1] if len(args)>1 else "",
                             int(args[2]) if action == "answer" else None)
    if state["done"]:
        return screen(heading + f"Все задания пройдены! Всего — {state['total']}. Ошибок — {state['errors']}.",
                      [[button("Пройти ещё раз", "start:" + key)], back])
    stem = key + ":" + state["token"]
    text = heading + state["context"] + "\n\n"
    if state["picked"] is None:
        options = [[button(label, f"answer:{stem}:{i}")] for i, label in enumerate(state["options"])]
        return screen(text + state["prompt"] + f"\n\nОсталось заданий — {state['left']}.",
                      options + [[button("Правило", "info:" + key), *back]])
    good = state["options"][state["correct"]]
    text += state["prompt"].replace("___", good) + "\n\n"
    if state["picked"] == state["correct"]:
        text += "Верно! "
    else:
        text += f"Твой ответ — {state['options'][state['picked']]}. Верно — {good}. Вернёмся к этому заданию.\n"
    return screen(text + state["why"], [[button("Дальше", "next:" + stem)], back])
