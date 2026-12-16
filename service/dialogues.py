"""Short authored conversations. Only the server follows the choice graph."""
import json
from pathlib import Path
import secrets
import time

from .activity import init, record, today


SCENARIOS = {item["key"]: item for item in json.loads(Path(__file__).with_suffix(".json").read_text("utf8"))}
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
    state = {k: scene[k] for k in ("key", "title", "goal", "role", "total")}
    state.update(token=token, history=history, mistakes=mistakes, tried=tried,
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
            item = {k: scene[k] for k in ("key", "title", "goal", "total")}
            item.update(active=key in sessions and not sessions[key][0],
                        completed=key in dates, today=dates.get(key) == day)
            items.append(item)

        def priority(item):
            key = item["key"]
            # Resume unfinished practice first, then introduce new conversations in order.
            if item["active"]:
                return (0, -sessions[key][1])
            return (1, dates.get(key, ""))

        return {"scenarios": items, "next": min(items, key=priority)["key"]}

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
