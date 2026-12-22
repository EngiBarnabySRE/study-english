"""Authored conversations by level. Only the server follows the choice graph.

The first eight short ones are in dialogues.json. The longer ones are in talks/<level>.txt:

    # key | title | who speaks | icon | goal      a new conversation
    @node What the other person says              a step, the first one is called start
    ? What the learner has to say
    ! A hint
    + A good reply | why > the next step
    - A wrong reply | why
    = A good last reply | why | How the conversation ends
"""
import hashlib
import json
from pathlib import Path
import secrets
import time

from . import starting
from .activity import init, record, today


LEVELS = ("A1", "A2", "B1", "B2")


def _reply(kind, text):
    say, why = text.split(" | ", 1)
    if kind == "+":
        why, step = why.rsplit(" > ", 1)
        return {"say": say, "why": why, "next": step}
    if kind == "=":
        why, end = why.split(" | ")
        return {"say": say, "why": why, "end": end}
    return {"say": say, "why": why}


def _mixed(choices, place):
    """The files list good replies first. Learners see another order, and it never changes:
    an unfinished conversation is stored as the places of the chosen replies."""
    order = sorted(range(len(choices)), key=lambda i: hashlib.sha256(f"{place}/{i}".encode()).digest())
    return [choices[i] for i in order]


def _talks(level, source):
    for block in source.split("\n# "):
        head, *lines = block.removeprefix("# ").strip().split("\n")
        key, title, role, icon, goal = head.split(" | ")
        nodes = {}
        for line in lines:
            kind, text = line[0], line[1:].strip()
            if kind == "@":
                name, said = text.split(" ", 1)
                node = nodes[name] = {"line": said, "choices": []}
            elif kind in "?!":
                node["task" if kind == "?" else "hint"] = text
            else:
                node["choices"].append(_reply(kind, text))
        for name, node in nodes.items():
            node["choices"] = _mixed(node["choices"], f"{key}/{name}")
        yield {"key": key, "level": level, "icon": icon, "title": title, "goal": goal, "role": role, "nodes": nodes}


def _measure(scene):
    """Write into every step how many replies are left on its longest way to the end."""
    def left(name):
        node = scene["nodes"][name]
        if "left" not in node:
            node["left"] = 1 + max(left(c["next"]) if "next" in c else 0 for c in node["choices"])
        return node["left"]
    scene["total"] = left("start")
    return scene


def _load():
    here = Path(__file__).parent
    short = json.loads((here / "dialogues.json").read_text("utf8"))
    for level in LEVELS:
        yield from _talks(level, (here / "talks" / f"{level}.txt").read_text("utf8"))
        yield from (scene for scene in short if scene["level"] == level)


SCENARIOS = {scene["key"]: _measure(scene) for scene in _load()}
STALE = "Диалог уже изменился. Открой его из списка, чтобы продолжить."


def _view(scene, token, picks):
    """Rebuild the conversation from a bounded list of choices, including mistakes."""
    node = scene["nodes"]["start"]
    history, mistakes, tried = [], [], []
    ending = None
    for picked in picks:
        if (ending or type(picked) is not int or picked in tried
                or not 0 <= picked < len(node["choices"])):
            raise ValueError("Выбери доступную реплику.")
        answer = node["choices"][picked]
        if "next" not in answer and "end" not in answer:
            tried.append(picked)
            mistakes.append({"say": answer["say"], "why": answer["why"]})
            continue
        history.append({"line": node["line"], "say": answer["say"], "why": answer["why"],
                        "first": not tried})
        tried = []
        if "next" in answer:
            node = scene["nodes"][answer["next"]]
        else:
            ending = answer["end"]
    state = {k: scene[k] for k in ("key", "level", "title", "goal", "role")}
    state.update(token=token, history=history, mistakes=mistakes, tried=tried,
                 total=len(history) + (0 if ending else node["left"]),
                 score=sum(turn["first"] for turn in history), done=bool(ending),
                 line=ending or node["line"])
    if not ending:
        state.update(task=node["task"], hint=node["hint"],
                     choices=[choice["say"] for choice in node["choices"]])
    return state


class Dialogues:
    def __init__(self, db):
        self.db = db
        init(db)
        db.execute("""create table if not exists dialogue_sessions(
            scenario text primary key, token text not null, picks text not null,
            finished integer not null, touched integer not null)""")

    def _menu(self, day):
        dates = dict(self.db.execute("""select item, max(day) from activity
            where area='dialogues' and day<=? group by item""", (day,)))
        sessions = {key: (finished, touched) for key, finished, touched in
                    self.db.execute("select scenario,finished,touched from dialogue_sessions")}
        items = []
        for key, scene in SCENARIOS.items():
            item = {k: scene[k] for k in ("key", "level", "icon", "title", "goal", "total")}
            item.update(active=key in sessions and not sessions[key][0],
                        completed=key in dates, today=dates.get(key) == day)
            items.append(item)

        level = LEVELS.index(self._level(sessions))

        def priority(item):
            key = item["key"]
            # Resume unfinished practice first, then introduce new conversations of the level
            # and of the levels above it, and only then repeat the oldest ones.
            if item["active"]:
                return (0, -sessions[key][1])
            if not item["completed"]:
                return (1, (LEVELS.index(item["level"]) - level) % len(LEVELS))
            return (2, dates[key])

        return {"scenarios": items, "next": min(items, key=priority)["key"], "level": LEVELS[level]}

    def _level(self, sessions):
        """The level of the last opened conversation, or the one chosen at the start."""
        # The short conversations are older than the levels, so opening them says nothing about the level.
        opened = [(touched, key) for key, (_, touched) in sessions.items() if SCENARIOS[key]["total"] > 3]
        if opened:
            return SCENARIOS[max(opened)[1]]["level"]
        start = starting.chosen(self.db)
        return start if start in LEVELS else LEVELS[-1] if start else LEVELS[0]

    def daily(self, day):
        menu = self._menu(day)
        return {"completed": sum(item["today"] for item in menu["scenarios"]),
                "total": len(menu["scenarios"]), "title": SCENARIOS[menu["next"]]["title"]}

    def __call__(self, payload=None):
        if payload is None:
            return self._menu(today())
        if not isinstance(payload, dict):
            raise ValueError("Выбери действие в диалоге.")
        action = payload.get("action")
        if action not in ("start", "answer", "restart", "next"):
            raise ValueError("Неизвестное действие в диалоге.")
        fields = {"action"}
        if action != "next":
            fields.add("key")
        if action in ("answer", "restart"):
            fields.add("token")
        if action == "answer":
            fields.add("picked")
        if set(payload) != fields:
            raise ValueError("Проверь параметры диалога.")
        with self.db:
            key = self._menu(today())["next"] if action == "next" else payload["key"]
            if not isinstance(key, str) or key not in SCENARIOS:
                raise ValueError("Такого диалога нет.")
            scene = SCENARIOS[key]
            row = self.db.execute(
                "select token,picks,finished from dialogue_sessions where scenario=?", (key,)
            ).fetchone()
            if action in ("start", "next"):
                if row and (not row[2] or action == "start"):
                    return _view(scene, row[0], json.loads(row[1]))
                picks = []
            else:
                if not row or payload["token"] != row[0] or bool(row[2]) != (action == "restart"):
                    raise ValueError(STALE)
                picks = [] if action == "restart" else [*json.loads(row[1]), payload["picked"]]
            token = secrets.token_hex(12)
            state = _view(scene, token, picks)
            result = self.db.execute("""insert into dialogue_sessions values(?,?,?,?,?)
                on conflict(scenario) do update set token=excluded.token, picks=excluded.picks,
                    finished=excluded.finished, touched=excluded.touched
                where dialogue_sessions.token=?""",
                (key, token, json.dumps(picks), state["done"], time.time_ns(), row[0] if row else None))
            if not result.rowcount:
                raise ValueError(STALE)
            if state["done"]:
                record(self.db, "dialogues", key, not state["mistakes"])
            return state
