"""Practice and delayed recall for the two meanings of remember.

Only public() goes to the learner. Translations are matched as whole sentences.
Diagnostics describe recognizable mistakes, not arbitrary unmatched answers.
"""
from functools import lru_cache
import re
import unicodedata


def _normalize(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    text = re.sub(r"[’‘ʼ\x60]", "'", text)
    text = re.sub(r"\b(do|did|does|could|would)\s*n\s*[' ]?\s*t\b", r"\1 not", text)
    text = re.sub(r"\bcan\s*[' ]?\s*t\b|\bcan not\b", "cannot", text)
    text = re.sub(r"\b(i|we)\s*'\s*ve\b", r"\1 have", text)
    text = re.sub(r"\bi\s*'\s*d left\b", "i had left", text)
    return " ".join(re.findall(r"\w+", text))


def public(task):
    fields = ("id", "kind", "skill", "stage", "context", "prompt", "scene", "hint")
    return {**{k: task[k] for k in fields if k in task}, "options": list(task["options"])}


def uses_all_parts(text, options):
    """Check one use per block without precomputing all possible sentences."""
    @lru_cache(None)
    def match(rest, remaining):
        if not remaining:
            return rest == ""
        return any(rest.startswith(piece+" ") and match(rest[len(piece)+1:], remaining[:i]+remaining[i+1:])
                   for i, piece in enumerate(remaining))
    return match(text+" ", tuple(options))


def valid(task, text):
    """Refuse an answer that this kind of exercise can't have."""
    if not isinstance(text, str) or not text.strip() or len(text) > 400:
        raise ValueError("Введи ответ от 1 до 400 символов.")
    if task["kind"] == "choice" and text not in task["options"]:
        raise ValueError("Выбери один из предложенных вариантов.")
    if task["kind"] == "order" and not uses_all_parts(text, task["options"]):
        raise ValueError("Собери фразу из всех предложенных частей.")


def check(task, text):
    value = _normalize(text)
    correct = value == _normalize(task["answer"])
    if not correct and task["kind"] == "write":
        correct = bool(task["accept"].fullmatch(value))
    result = {"correct": correct, "example": task["example"], "why": task["why"]}
    if correct:
        return result
    if task["kind"] == "choice":
        result["why"] = task["mistakes"].get(value, "Выбери один из вариантов, подходящих к пропуску.")
    elif task["kind"] == "order":
        result["why"] = ("После didn’t нужна начальная форма remember. Сначала скажи, что не помнил "
                         "тогда, затем добавь, какое событие не мог вспомнить.")
    else:
        for pattern, message in task["mistakes"]:
            if pattern.search(value):
                result["why"] = message
                break
        else:
            result["uncertain"] = True
            result["why"] = ("Не удалось уверенно проверить эту формулировку. Возможны и другие переводы. "
                             "Сравни смысл с примером и попробуй ещё раз.")
    if task.get("tip"):
        result["tip"] = task["tip"]
    return result


def _choice(key, skill, context, prompt, options, answer, why, mistakes, hint):
    return dict(id=key, kind="choice", skill=skill, stage="guided", context=context, prompt=prompt,
                options=options, answer=answer, example=prompt.replace("___", answer), why=why,
                mistakes={_normalize(k): v for k, v in mistakes.items()}, hint=hint)


def _write(key, skill, context, example, accept, why, mistakes, tip, *, stage="mixed", scene=None):
    item = dict(id=key, kind="write", skill=skill, stage=stage, context=context, prompt="", options=[],
                answer=example, example=example, accept=re.compile(accept), why=why,
                mistakes=[(re.compile(p), msg) for p, msg in mistakes], tip=tip)
    if scene:
        item["scene"] = scene
    return item


_GOAL = r"(?:remembered|did not forget) to "
_EVENT = r"(?:can |still |can still |still can )?(?:remember|recall) "
_NOW = r"(?:do not|cannot) (?:remember|recall) "
_THEN = r"(?:did not|could not) (?:remember|recall) "
_AUX = (r"\b(?:do|did|does) not (?:remembered|forgot|forgets|remembers)\b",
        "После do, does или did оставь remember или forget в начальной форме. "
        "Время уже выражено вспомогательным глаголом.")
_TO_ING = (r"\b(?:remember|remembered|forget|forgot) to "
           r"(?:putt|plac|send|shar|tak|bring|pack|grabb|turn|switch|book|reserv|call|giv|hand|"
           r"leav|upload|check|sett|ring|email|text|phon)ing\b",
           "В этих сочетаниях после to нужен глагол в начальной форме. "
           "Если вспоминаешь сам эпизод, оставь форму на -ing без to.")
_BARE_EVENT = (r"\b(?:remember|remembered|recall|recalled) "
               r"(?:put|place|turn|switch|book|reserve|give|hand|leave|upload|check|look)\b",
               "Ты поставил действие в начальной форме сразу после глагола памяти. "
               "Чтобы передать воспоминание о событии, попробуй форму на -ing.")
_BARE_GOAL = (r"\b(?:remembered|remember|did not forget|forget) "
              r"(?:send|text|share|bring|take|grab|pack|call|phone|ring|give|email|set)\b",
              "Для задачи, которую не забыли выполнить, перед действием нужно to. "
              "После remembered to поставь глагол в начальной форме.")
_TO_PAST = (r"\b(?:remembered|remember|forget|forgot) to (?:sent|shared|brought|took|called|gave|emailed)\b",
            "После to нужна начальная форма глагола. Прошедшее время уже передаёт remembered или didn’t.")


def _goal(key, context, example, action, why, tip, *, subject="i", recipient=None, extra=(), **kw):
    """A completed task. The negative of forget is a valid alternative."""
    mistakes = [
        _AUX, _TO_ING, _BARE_GOAL, _TO_PAST, *extra,
        (r"\b(?:did not remember|forgot) to\b",
         "Получилось, что о деле забыли. Для выполненной задачи подойдут remembered to или didn’t forget to."),
        (r"\b(?:remembered|remember|recall|recalled) (?:send|bring|tak|pack|grabb|call|phon|ring|"
         r"shar|text|email|giv)ing\b",
         "С формой на -ing вспоминаешь сам эпизод. Здесь важно, что вовремя вспомнили о задаче и выполнили её."),
        (r"\b(?:remember|remembers|do not forget|does not forget) to\b",
         "Так можно сказать о привычке. Здесь дело уже сделано, поэтому перенеси глагол памяти в прошлое."),
    ]
    if recipient:
        missing, message = recipient
        mistakes.insert(0, (rf"^{subject} {_GOAL}{missing}$", message))
    return _write(key, "meaning", context, example, rf"{subject} {_GOAL}{action}", why,
                  mistakes, tip, **kw)


def _memory(key, context, example, event, why, tip, *, tense="positive", clause=None, extra=(), **kw):
    """Recollection of an event, with the time of remembering chosen separately."""
    prefix = {"positive": _EVENT, "now": _NOW, "then": _THEN}[tense]
    body = event if not clause else rf"(?:{event}|{clause})"
    accept = sentence = rf"i {prefix}{body}"
    if tense != "positive":
        adverb = {"now": "now|right now|at the moment",
                  "then": "then|back then|at the time|at that moment|at that point"}[tense]
        accept = rf"(?:{sentence}|(?:{adverb}) {sentence}|{sentence} (?:{adverb}))"
    mistakes = [
        _AUX, _TO_ING, _BARE_EVENT, *extra,
        (r"\b(?:remember|remembered|forgot|forget) to\b",
         "С to речь идёт о том, вспомнил ли ты о задаче вовремя. Здесь важно, помнишь ли ты "
         "само событие. Попробуй форму на -ing."),
    ]
    if tense == "then":
        mistakes.append((rf"\b{_NOW}",
                         "Ты говоришь «не помню сейчас». По смыслу ты не помнил именно тогда. "
                         "Перенеси в прошлое глагол памяти, форму события оставь прежней."))
    elif tense == "now":
        mistakes.append((rf"\b{_THEN}",
                         "Получилось «тогда я не помнил». Событие могло произойти раньше, "
                         "а вспомнить его не получается сейчас. Для «сейчас» подойдёт don’t remember."))
    if tense != "positive":
        mistakes.append((r"^(?:i |now i |then i )(?:remember|remembered|recall|recalled) \w+ing\b",
                         "Здесь пропало отрицание. У тебя получилось, что воспоминание есть, "
                         "хотя по смыслу человек не может вспомнить событие."))
    else:
        mistakes += [
            (r"\b(?:do not|cannot|did not|could not) (?:remember|recall)\b",
             "Ты добавил отрицание. В этой ситуации событие сохранилось в памяти."),
            (r"\bi (?:remembered|recalled)\b",
             "Ты написал «я вспомнил». Здесь говоришь «я помню» прямо сейчас, хотя само событие уже прошло."),
        ]
    return _write(key, "meaning" if tense == "positive" else "time", context, example, accept, why,
                  mistakes, tip, **kw)


_LIGHT = (r"(?:off the kitchen lights?|the kitchen lights? off|off the lights? in the kitchen|"
          r"the lights? in the kitchen off|the lights? off in the kitchen|it off)")


TASKS = [
    _choice(
        "lake", "meaning", "Ты смотришь на старое фото и вспоминаешь, как в детстве плавал в этом озере.",
        "I remember ___ in this lake as a child.", ["to swim", "swimming", "swam"], "swimming",
        "Ты плавал в детстве, а вспоминаешь об этом сейчас. Само событие передаёт swimming.",
        {"to swim": "С to swim получилась бы задача не забыть поплавать. На фото ты узнаёшь место из детства.",
         "swam": "Форма swam подошла бы в отдельном предложении I swam here. "
                 "Сразу после remember воспоминание о плавании передай через swimming."},
        "Что возникло раньше, само событие или мысль о нём?",
    ),
    _choice(
        "plants", "meaning", "Сосед попросил полить цветы. Ты вовремя вспомнил о просьбе и полил их.",
        "I remembered ___ the plants.", ["to water", "watered", "watering"], "to water",
        "Сначала ты вспомнил о просьбе, потом полил цветы. Remembered to water передаёт оба шага.",
        {"watering": "С watering ты вспомнил бы, как уже поливал цветы. Здесь мысль о просьбе появилась до полива.",
         "watered": "Прошлое уже выражено через remembered. Для действия, о котором вспомнил вовремя, "
                    "возьми to и начальную форму глагола."},
        "Ты вспоминаешь сам полив или то, что нужно сделать?",
    ),
    _choice(
        "window", "time", "Сейчас ты не помнишь, закрывал ли вчера окно. Оно могло остаться открытым.",
        "I ___ the window last night.",
        ["didn't remember closing", "didn't remember to close", "don't remember closing"],
        "don't remember closing",
        "Сейчас не помнишь, поэтому don’t remember. Вчера мог закрыть окно, а мог и не закрыть.",
        {"didn't remember closing": "Получилось, что ты не помнил об этом в прошлом. "
                                    "Вчера ты мог закрыть окно, а сомневаешься именно сейчас.",
         "didn't remember to close": "Ты сказал, что забыл закрыть окно. По условию ты не уверен, "
                                      "закрывал ли его, и говоришь об этом сейчас."},
        "Вчера относится к окну. Когда ты пытаешься вспомнить, что с ним сделал?",
    ),
    dict(id="ticket", kind="order", skill="time", stage="guided",
         context="Ты рассказываешь о вчерашней поездке. В тот момент ты не помнил, как платил за билет.",
         hint="Сначала укажи, кто не помнил и когда. Затем назови событие, которое не удалось вспомнить.",
         prompt="", options=["for the ticket", "remember", "I", "paying", "didn't"],
         answer="I didn't remember paying for the ticket", example="I didn't remember paying for the ticket.",
         why="Тогда ты не помнил сам момент оплаты. Didn’t относится к remember, "
             "а paying называет событие. Это не означает, что ты забыл заплатить."),
    _memory(
        "keys", "Я помню, как положил ключи в сумку.", "I remember putting the keys in my bag.",
        r"(?:putting|having put|placing) (?:(?:the|my) )?keys (?:in|into|inside) (?:my|the|a) (?:bag|handbag|purse)",
        "Сначала ты положил ключи в сумку, а теперь вспоминаешь, как это было.",
        "Начни с I remember. У put в форме на -ing удваивается t.",
    ),
    _goal(
        "link", "Я не забыл отправить ей ссылку.", "I remembered to send her the link.",
        r"(?:(?:send|text|email) (?:her (?:the|a) link|(?:the|a) link to her)|share (?:the|a) link with her)",
        "Ты вспомнил про ссылку и отправил её. Адресата можно указать двумя способами, "
        "например send her the link или send the link to her.",
        "Проверь два места. Что нужно было сделать? Кому предназначалась ссылка?",
        extra=[(r"\b(?:send|email|text|to|with) she\b",
                "She называет того, кто действует. Здесь она получает ссылку, поэтому нужна форма her."),
               (r"\b(?:send|email|text) him\b|\bto him$",
                "Ты написал «ему». Адресат здесь девушка, поэтому возьми her.")],
        recipient=(r"(?:send|text|email|share) (?:the|a) link",
                   "Ты передал, что не забыл отправить ссылку. Осталось добавить, кому именно. "
                   "Для «ей» подойдёт her после send или to her после the link."),
    ),
    _write(
        "map", "transfer", "Мы остановились, чтобы посмотреть на карту.", "We stopped to look at the map.",
        r"we (?:stopped|paused) (?:in order )?to (?:look at|check|consult|take a look at) (?:the|a|our) map",
        "Вы сделали остановку. To look at the map объясняет, зачем остановились.",
        [(r"\bstopped (?:looking|checking|consulting)\b",
          "Так получилось, что вы перестали смотреть на карту. Здесь вы сделали паузу, чтобы её посмотреть."),
         (r"\bstopped to look (?:the|a|our) map\b",
          "Цель остановки ты передал. После look добавь at перед предметом, на который смотришь.")],
        "Проверь, можно ли передать «чтобы» через in order to.",
    ),
    _write(
        "bottles", "transfer", "Мы перестали покупать воду в бутылках.", "We stopped buying bottled water.",
        r"we (?:stopped|quit|have stopped) buying (?:bottled water|water in bottles|bottles of water)",
        "Покупка воды была привычкой, которая закончилась. После stopped действие передаёт buying.",
        [(r"\bstopped (?:in order )?to buy\b",
          "Ты написал, что вы остановились ради покупки воды. По условию вы перестали её покупать."),
         (r"\bstopped buy\b", "После stopped назови прекратившееся занятие формой buying.")],
        "Что именно вы перестали делать? Поставь это действие после stopped в форме на -ing.",
    ),
    _goal(
        "station", "Я не забыл взять билеты.", "I remembered to bring the tickets.",
        r"(?:bring|take|pack|grab) (?:the tickets|our tickets|my tickets|them)(?: with me)?",
        "Ты вовремя вспомнил о билетах и взял их. В ответе другу можно заменить the tickets на them.",
        "Можно начать с I remembered to или I didn’t forget to.", stage="story",
        scene="По пути на вокзал\n— We’re almost there. Have you got the tickets?\n— …",
    ),
    _memory(
        "light", "Я не помню, выключал ли я свет на кухне.", "I don't remember turning off the kitchen light.",
        rf"(?:turning|switching) {_LIGHT}",
        "Ты сомневаешься сейчас. Свет мог быть выключен. Если сказать I didn’t remember to turn it off, "
        "друг решит, что ты забыл это сделать.",
        "В коротком ответе можно заменить свет на it. Местоимение встанет перед off.",
        tense="now", stage="story",
        scene="На вокзале через минуту\n— Good, we’ve got the tickets. Did you turn off the kitchen light?\n"
              "— …\n— Let’s ask our neighbor to check.",
        clause=rf"(?:if|whether) i (?:have )?(?:turned|switched) {_LIGHT}",
        extra=[(r"\b(?:did not remember|forgot) to\b",
                "Ты сказал, что забыл выключить свет. Здесь важно, что сейчас не можешь вспомнить, "
                "выключал ли его. Передай именно сомнение."),
               (r"\b(?:turning|switching) off it\b",
                "Ты выбрал форму на -ing. Местоимение it нужно поставить между глаголом и off.")],
    ),
]


# Each pair is new. The first one keeps the event fixed to isolate the time
# at which the speaker is trying to recall it.
_ROOM = r"(?:booking|reserving) (?:this|the) (?:hotel )?room"
_ALARM = r"(?:the|my|an) alarm(?: clock)?"
_TURN_OFF = r"(?:it off|(?:the|my) alarm(?: clock)? off|off (?:the|my) alarm(?: clock)?)"
REVIEWS = [
    [
        _memory(
            "room_now", "Я не помню, как бронировал этот номер.", "I don't remember booking this room.",
            _ROOM, "Сейчас ты не помнишь момент бронирования. Время самой поездки тут ничего не меняет.",
            "Какое время у слов «я не помню»?", tense="now", stage="review",
        ),
        _memory(
            "room_then", "Тогда я не помнил, как бронировал этот номер.",
            "At the time, I didn't remember booking this room.",
            _ROOM, "На тот момент ты не помнил, как бронировал номер. За прошлое отвечает didn’t, "
            "а форма booking остаётся прежней.",
            "Слово «тогда» относится к памяти. Можешь передать его через at the time.",
            tense="then", stage="review",
        ),
    ],
    [
        _goal(
            "call", "Я не забыл позвонить ему.", "I remembered to call him.",
            r"(?:(?:call|phone|ring) him(?: up)?|give him a (?:call|ring))",
            "Ты вовремя вспомнил о звонке и позвонил. После call сразу укажи, кому звонил.",
            "Подойдут remembered to или didn’t forget to. Для «ему» возьми him.", stage="review",
            extra=[(r"\bto call to him\b", "После call укажи адресата сразу, без второго to. Получится call him."),
                   (r"\bto (?:phone|call|ring) (?:he|his)\b", "Для «ему» после call нужна форма him.")],
            recipient=(r"(?:call|phone|ring)", "Ты передал действие, но пропал адресат. Добавь him после call."),
        ),
        _memory(
            "badge", "Я помню, как отдал ей пропуск.", "I remember giving her the pass.",
            r"(?:giving|handing) (?:her (?:my|the) (?:pass|badge)|(?:my|the) (?:pass|badge) to her)",
            "В памяти осталась сама передача пропуска. Можно сказать giving her the pass или giving the pass to her.",
            "Вспомни, что ты уже сделал и кому отдал пропуск.", stage="review",
            extra=[(rf"^i {_EVENT}(?:giving|handing) (?:my|the) (?:pass|badge)$",
                    "Ты описал сам момент передачи. Добавь адресата «ей» через her или to her.")],
        ),
    ],
    [
        _memory(
            "coat", "В тот момент я не помнил, что оставил там пальто.",
            "I didn't remember leaving my coat there.", r"(?:leaving|having left) (?:my|the) coat there",
            "Тогда ты не мог вспомнить, как оставил пальто. Про то, помнишь ли ты это сейчас, фраза ничего не говорит.",
            "Перенеси «не помнил» в прошлое. Действие с пальто можно выразить через leaving.",
            clause=r"(?:that )?i (?:had )?left (?:the|my) coat there",
            tense="then", stage="review",
        ),
        _memory(
            "file", "Я не помню, загружал ли я этот файл на сервер.",
            "I don't remember uploading this file to the server.",
            r"uploading (?:this|the) file (?:to|onto) the server",
            "Сейчас нельзя уверенно сказать, была ли загрузка. Передать сомнение можно через "
            "remember uploading или remember if I uploaded.",
            "Выбери время для «не помню». Для загрузки на сервер подойдёт upload.",
            clause=r"(?:if|whether) i (?:have )?uploaded (?:this|the) file (?:to|onto) the server",
            tense="now", stage="review",
        ),
    ],
    [
        _write(
            "price", "transfer", "Мы перестали обсуждать цену.", "We stopped discussing the price.",
            r"we (?:have )?(?:stopped|quit) (?:discussing|talking about) the price",
            "Речь о завершении разговора. Stopped to discuss означало бы, что вы сделали паузу ради обсуждения.",
            [(r"\bstopped (?:in order )?to\b", "С to получается, что вы остановились ради разговора. "
              "По условию вы как раз закончили его."),
             (r"\bdiscussing about\b", "Форма discussing подходит. После discuss цена идёт сразу, "
              "а предлог about нужен в сочетании talk about.")],
            "После stopped назови занятие, которое закончилось.", stage="review",
        ),
        _goal(
            "report", "Она не забыла прислать мне отчёт.", "She remembered to send me the report.",
            r"(?:send|email) (?:me (?:the|a) report|(?:the|a) report to me)",
            "Она вспомнила о просьбе и отправила отчёт. Me указывает, кому он предназначался.",
            "Проверь, где стоят she и me. Кто отправил отчёт и кто его получил?",
            subject="she", stage="review",
            recipient=(r"(?:send|email) (?:the|a) report",
                       "С отправкой всё верно. Потерялось «мне», добавь me после send или to me после report."),
        ),
    ],
    [
        _memory(
            "schedule", "Я помню, как проверял расписание.", "I remember checking the schedule.",
            r"(?:checking|looking at) the (?:schedule|timetable)",
            "Ты вспоминаешь саму проверку расписания. Мысль о необходимости проверить его передавалась бы иначе.",
            "Для «проверять» подойдёт check. Проверка произошла до воспоминания.", stage="review",
        ),
        _write(
            "alarm", "time", "Я не забыл завести будильник, но не помню, как его выключал.",
            "I remembered to set the alarm, but I don't remember turning it off.",
            rf"i {_GOAL}set {_ALARM} but (?:i )?{_NOW}(?:turning|switching) {_TURN_OFF}",
            "В первой части ты вовремя вспомнил про будильник. Во второй говоришь о том, "
            "что сейчас не можешь вспомнить сам момент выключения.",
            [_AUX, _TO_ING, _BARE_EVENT, _BARE_GOAL, _TO_PAST,
             (rf"\bbut (?:i )?{_THEN}", "После but ты написал «тогда не помнил». В оригинале "
              "«не помню» относится к настоящему. Проверь время именно во второй части."),
             (r"\bbut (?:i )?.*remember to\b", "После but получилось, что ты забыл выключить будильник. "
              "Смысл другой. Ты не помнишь самого момента выключения."),
             (r"^i (?:remember|remembered) setting\b", "В первой части ты вспоминаешь сам момент установки "
              "будильника. Нужно показать, что о задаче вовремя вспомнили и выполнили её."),
             (r"^i (?:do not forget|remember) to\b", "Первая часть сейчас звучит как привычка. "
              "Здесь ты говоришь об одном выполненном деле в прошлом."),
             (r"^i (?:did not remember|forgot) to\b", "Получилось, что будильник ты забыл завести. "
              "Передай «не забыл» через remembered to или didn’t forget to."),
             (r"\b(?:turning|switching) off it\b", "В сочетании turn off с местоимением поставь it между "
              "двумя частями глагола. Получится turning it off.")],
            "Разбери части по отдельности. Когда вспомнил о задаче? Когда не можешь вспомнить действие?",
            stage="review",
        ),
    ],
]
