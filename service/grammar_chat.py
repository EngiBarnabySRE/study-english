"""Cheat sheets of the course in the chat: level, unit, topic."""
import html
import re

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from . import coursebook
from .grammar_lesson import StalePractice

MARKED = re.compile(r"`([^`]+)`|\*\*([^*]+)\*\*")


def button(label, data):
    return InlineKeyboardButton(text=label, callback_data="g:" + data)


def screen(text, rows):
    return {"text": text, "parse_mode": "HTML", "reply_markup": InlineKeyboardMarkup(inline_keyboard=rows)}


def rich(text):
    """`English [focus]` becomes italic with a bold focus."""
    def show(match):
        if match[2]:
            return "<b>" + match[2] + "</b>"
        return "<i>" + re.sub(r"\[([^\[\]]+)\]", r"<b>\1</b>", match[1]) + "</i>"
    return MARKED.sub(show, html.escape(text, quote=False))


def table(head, rows):
    """A chat has no tables, so a row takes one line. With three columns and more the extra cells name themselves."""
    for row in rows:
        first, *rest = [rich(cell) for cell in row]
        if len(rest) == 1:
            yield (first + " — " if first else "") + rest[0]
        else:
            named = [f"{rich(name)}: {cell}" for name, cell in zip(head[1:], rest) if cell]
            yield "• " + (first + "\n" if first else "") + "\n".join("  " + line for line in named)


def blocks(items):
    for block in items:
        if isinstance(block, str):
            yield rich(block)
        elif "rows" in block:
            yield "\n".join(table(**block))
        elif "steps" in block:
            yield "\n".join(f"{i}. {rich(step)}" for i, step in enumerate(block["steps"], 1))
        elif "label" in block:
            yield f"<b>{html.escape(block['label'], quote=False)}</b>. {rich(block['text'])}"
        else:
            yield rich("`" + block["english"] + "`") + "\n" + rich(block["ru"]) + "\n" + rich(block["note"])


def sheet_text(key):
    sheet = coursebook.sheet(key)
    parts = [f"<b>{sheet['level']} · {int(sheet['code'][2:])}. {html.escape(sheet['title'], quote=False)}</b>"]
    for section in sheet["sections"]:
        parts.append(f"<b>{html.escape(section['title'], quote=False)}</b>\n" + "\n".join(blocks(section["blocks"])))
    return "\n\n".join(parts)


async def sheet_screen(store, uid, data="g:level:"):
    _, action, *args = data.split(":")
    value = args[0] if len(args) == 1 else ""
    if action == "level":
        course = await store.call(uid, "grammar")
        level = value or course["level"]
        if level not in coursebook.LEVELS:
            raise StalePractice
        rows = [[button(("✓ " if name == level else "") + name, "level:" + name) for name in coursebook.LEVELS]]
        for block, keys in coursebook.BLOCKS.items():
            item = coursebook.PLAN[keys[0]]
            if item["level"] == level:
                rows.append([button(item["unit"], "block:" + block)])
        return screen(f"<b>Шпаргалки по грамматике · {level}</b>\n\nВыбери раздел, потом тему. На каждой карта форм, "
                      f"алгоритм и примеры.\n\nВ курсе пройдено уроков — {course['solved']} из {course['total']}. "
                      "Сам урок с практикой открывается в приложении.", rows)
    if action == "block" and value in coursebook.BLOCKS:
        keys = coursebook.BLOCKS[value]
        item = coursebook.PLAN[keys[0]]
        rows = [[button(f"{int(coursebook.PLAN[k]['code'][2:])}. {coursebook.PLAN[k]['title']}", "sheet:" + k)] for k in keys]
        return screen(f"<b>{item['level']} · {html.escape(item['unit'], quote=False)}</b>\n\n"
                      f"{html.escape(item['goal'], quote=False)}.", rows + [[button("← К разделам", "level:" + item["level"])]])
    if action == "sheet" and value in coursebook.PLAN:
        return screen(sheet_text(value), [[button("← К темам", "block:" + coursebook.PLAN[value]["block"])]])
    raise StalePractice
