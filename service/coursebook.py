"""Authored curriculum. Keep answer keys and unapplied reviews on the server."""
from collections import defaultdict
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from random import Random
import re
import unicodedata

from . import mistakes, remember_tasks
from .mistakes import equivalent

ROOT = Path(__file__).with_name("course")
PILOT = 'remember_forms'
LEVELS = ('A1', 'A2', 'B1', 'B2')
CIRCLE = 6
LESSON = 10 + CIRCLE


def plan():
    items = {}
    level, number = '', 0
    for line in (ROOT / 'plan.txt').read_text('utf-8-sig').splitlines():
        if not line.strip():
            continue
        first, name, focus = [s.strip() for s in line.split('|')]
        if first.startswith('#'):
            number = number + 1 if first[1:].strip() == level else 1
            level, unit, goal = first[1:].strip(), name, focus
            continue
        key = PILOT if first == 'B212' else first
        if not first.startswith(level) or key in items:
            raise ValueError(line)
        items[key] = dict(code=first,key=key,level=level,unit=unit,block=f'{level}-{number}',goal=goal,title=name,focus=focus)
    return items


PLAN = plan()
KEYS = {item['code']: key for key, item in PLAN.items()}
# Lessons of one unit, in order. Each unit ends with a test.
BLOCKS = {}
for _key, _item in PLAN.items():
    BLOCKS.setdefault(_item['block'], []).append(_key)
# The cheat sheets replaced twenty short lessons. Reading still marks its texts with their names,
# and a learner who passed one sees that on the sheet of the first lesson here.
SHORT = {name: [KEYS[code] for code in codes.split()] for name, codes in {
    'be_present': 'A101 A102', 'present_simple': 'A106', 'do_does': 'A107', 'there_is_are': 'A105',
    'present_continuous': 'A110 A206', 'past_simple': 'A117 A118', 'much_many': 'A111 A204',
    'comparatives': 'A114 A205', 'present_perfect': 'A214 A213 B101', 'past_continuous': 'A211 B105',
    'first_conditional': 'A219', 'passive_voice': 'B106', 'ask_tell_let_make': 'B114', 'try_stop': 'B117',
    'past_perfect': 'B103', 'remember_forms': 'B212', 'past_deductions': 'B204', 'third_conditional': 'B120',
    'passive_infinitive': 'B214', 'seem_perfect': 'B215'}.items()}
MARK = re.compile(r'\[([^\[\]]+)\]')


def plain(s):
    return MARK.sub(r'\1', s).strip()


def marked(s):
    match = MARK.search(s)
    if not match or s.count('[')!=1 or s.count(']')!=1 or '___' in s:
        raise ValueError('Expected one focus in ' + s)
    return match.group(1).strip()


PHRASE = re.compile(r'`([^`]*)`')
STEP = re.compile(r'(\d+)\. +(.+)')


def inline(text):
    """Check `English [focus]` and **bold** marks in running text."""
    text = text.strip()
    if text.count('`') % 2 or text.count('**') % 2:
        raise ValueError('Unpaired mark')
    for phrase in PHRASE.findall(text):
        rest = MARK.sub('', phrase)
        if not plain(phrase) or '[' in rest or ']' in rest:
            raise ValueError('Broken phrase ' + phrase)
    if '[' in PHRASE.sub('', text) or ']' in PHRASE.sub('', text):
        raise ValueError('Focus outside a phrase')
    return text


def table_row(line):
    if len(line) < 3 or not line.endswith('|'):
        raise ValueError('A table row must end with |')
    return [inline(cell) for cell in line[1:-1].split('|')]


def parse_theory(lines, codes):
    """Read the learner-facing explanations, independently of the graded tasks.

    The first character of a line decides what it is. AUTHORING.md lists the marks.
    """
    lessons = {}
    lesson = section = None
    for n, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line:
            continue
        try:
            if line.startswith('@'):
                code = line[1:]
                if code in lessons or code not in codes:
                    raise ValueError(f'Unexpected lesson {code}')
                lessons[code] = lesson = dict(sections=[])
                section = None
            elif lesson is None or 'check' in lesson:
                raise ValueError('Expected a lesson code')
            elif line.startswith(('# ', '## ')):
                marks, title = line.split(' ', 1)
                title = title.strip()
                if any(s['title'] == title for s in lesson['sections']):
                    raise ValueError(f'Duplicate title {title}')
                section = dict(title=title, blocks=[])
                if marks == '##':
                    section['summary'] = True
                elif any(s.get('summary') for s in lesson['sections']):
                    raise ValueError('A step cannot follow the summary')
                lesson['sections'].append(section)
            elif line.startswith('#') or section is None:
                raise ValueError('Expected a section title')
            elif line.startswith('?'):
                prompt, english, note = [part.strip() for part in line[1:].split('|')]
                if not prompt or not note or not marked(english):
                    raise ValueError('Incomplete check')
                lesson['check'] = dict(prompt=prompt, english=english, note=note)
            elif line.startswith('|'):
                cells = table_row(line)
                last = section['blocks'][-1] if section['blocks'] else None
                if isinstance(last, dict) and 'rows' in last:
                    if len(cells) != len(last['head']):
                        raise ValueError(f"Expected {len(last['head'])} cells, got {len(cells)}")
                    last['rows'].append(cells)
                else:
                    if len(cells) < 2:
                        raise ValueError('A table needs two columns')
                    section['blocks'].append(dict(head=cells, rows=[]))
            elif line.startswith('!'):
                label, text = [part.strip() for part in line[1:].split('|')]
                if not label or not text:
                    raise ValueError('Incomplete callout')
                section['blocks'].append(dict(label=label, text=inline(text)))
            elif match := STEP.fullmatch(line):
                last = section['blocks'][-1] if section['blocks'] else None
                if not (isinstance(last, dict) and 'steps' in last):
                    last = dict(steps=[])
                    section['blocks'].append(last)
                if int(match[1]) != len(last['steps']) + 1:
                    raise ValueError('Steps must be numbered in order')
                last['steps'].append(inline(match[2]))
            elif '|' in line:
                english, ru, note = [part.strip() for part in line.split('|')]
                if not ru or not note:
                    raise ValueError('Incomplete example')
                if not marked(english):
                    raise ValueError('Empty focus')
                section['blocks'].append(dict(english=english, ru=ru, note=inline(note)))
            else:
                section['blocks'].append(inline(line))
        except ValueError as exc:
            raise ValueError(f'Theory line {n}: {exc}') from exc
    if list(lessons) != codes:
        raise ValueError(f'Expected lessons in order {codes}, found {list(lessons)}')
    for code, lesson in lessons.items():
        if not lesson['sections'] or 'check' not in lesson or any(
                not s['blocks'] or any(isinstance(b, dict) and b.get('rows') == [] for b in s['blocks'])
                for s in lesson['sections']):
            raise ValueError(f'Incomplete theory for {code}')
    return lessons


@lru_cache(maxsize=4)
def theory_level(level):
    codes = [entry['code'] for entry in PLAN.values() if entry['level'] == level]
    with (ROOT / 'theory' / (level + '.txt')).open(encoding='utf-8-sig') as source:
        return parse_theory(source, codes)


def guide(key):
    # The pilot still uses its original session key and interactive examples.
    entry = PLAN[key]
    theory = theory_level(entry['level'])[entry['code']]
    return dict(material(key).guide, theory=theory)


def sheet(key):
    """The map of forms, the steps and worked phrases of one lesson, without its explanations."""
    item = PLAN[key]
    sections = theory_level(item['level'])[item['code']]['sections']
    return dict({k: item[k] for k in ('key', 'code', 'level', 'title', 'focus', 'unit')},
                sections=[s for s in sections if s.get('summary')])


def topic(key, task):
    """The lesson an exercise practises. A sentence from an earlier lesson belongs to that lesson."""
    return KEYS.get(task.get('origin'), key)


# Interchangeable words. A learner may pick either, so both sides of a comparison get one of them.
SAME = {other: word for word, others in {
    'someone': 'somebody', 'anyone': 'anybody', 'everyone': 'everybody', 'nobody': 'noone',
    'called': 'phoned', 'calling': 'phoning', 'taxi': 'cab', 'taxis': 'cabs', 'until': 'till', 'perhaps': 'maybe',
    'shop': 'store', 'shops': 'stores', 'flat': 'apartment', 'flats': 'apartments', 'film': 'movie', 'films': 'movies',
    'holiday': 'vacation', 'holidays': 'vacations', 'fridge': 'refrigerator', 'sofa': 'couch', 'tv': 'television',
    'bike': 'bicycle', 'bikes': 'bicycles', 'children': 'kids', 'mother': 'mum mom', 'father': 'dad',
    'grandmother': 'grandma', 'grandfather': 'grandpa', 'big': 'large', 'bigger': 'larger', 'biggest': 'largest',
    'learned': 'learnt', 'got': 'gotten', 'toward': 'towards', 'ok': 'okay', 'grey': 'gray', 'program': 'programme',
    'centre': 'center', 'theatre': 'theater', 'metre': 'meter', 'metres': 'meters', 'litre': 'liter', 'litres': 'liters',
    'kilometres': 'kilometers', 'cancelled': 'canceled', 'burned': 'burnt', 'dreamed': 'dreamt', 'spelled': 'spelt',
    'smelled': 'smelt',
}.items() for other in others.split()}
THINGS = 'wedding|morning|evening|building|meeting|painting|drawing|training|parking|spelling|ring|thing|king|living'
NUMBERS = ('one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen '
           'seventeen eighteen nineteen twenty').split()
SAME.update({str(i): word for i, word in enumerate(NUMBERS, 1)})
SAME.update(zip(('30', '40', '50', '60', '70', '80', '90'),
                'thirty forty fifty sixty seventy eighty ninety'.split()))
# `phone` is a verb only after one of these words. Elsewhere it is the thing in a pocket.
PHONE = re.compile(r"(^|\b(?:to|will|not|can|could|should|must|may|might|did|do|please|i|you|we|they) )phone\b")


def spelled(text):
    """Expand contractions, keeping ambiguous auxiliaries distinct, and use one spelling."""
    text = unicodedata.normalize('NFKC', text).casefold()
    text = re.sub(r"[’‘ʼ\x60]", "'", text)
    text = re.sub(r"\bwon't\b", "will not", text)
    text = re.sub(r"\bcan't\b|\bcannot\b", "can not", text)
    text = re.sub(r"\bshan't\b", "shall not", text)
    text = re.sub(r"n't\b", " not", text)
    for suffix, word in (("'m", "am"), ("'re", "are"), ("'ll", "will"), ("'ve", "have")):
        text = re.sub(suffix + r"\b", ' '+word, text)
    text = re.sub(r"\b(i|we|you|they|he|she|it|what|who|there|that)'d\b", r'\1 #d', text)
    text = re.sub(r"\b(he|she|it|what|who|there|where|how|when|that|here|why)'s\b", r'\1 #s', text)
    # My phone's ringing, but my sister's wedding.
    text = re.sub(r"\b(\w+)'s(?= (?:not )?(?!(?:%s)\b)\w+ing\b)" % THINGS, r'\1 #s', text)
    text = re.sub(r"\b(neighb|fav|col|lab)our", r"\1or", text)
    text = re.sub(r'\btravell(ed|ing)\b', r'travel\1', text)
    text = re.sub(r'\b(real|apolog|organ|recogn|memor)is(e|es|ed|ing)\b', r'\1iz\2', text)
    return re.sub(r"\bno one\b", 'nobody', re.sub(r" o'clock\b", '', text)).strip().replace('café','cafe')


def words(text):
    return re.findall(r"#[ds]|\w+(?:'\w+)*'?", text)


def forms(text):
    """Words for comparison. Interchangeable ones become the same."""
    return [SAME.get(word, word) for word in words(PHONE.sub(r'\1call', spelled(text)))]


DAY = '(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)'
MONTH = '(?:january|february|march|april|may|june|july|august|september|october|november|december)'
PART = '(?:morning|afternoon|evening|night)'
SEASON = '(?:spring|summer|autumn|winter)'
HOUR = '(?:noon|midnight|' + '|'.join(NUMBERS[:12]) + ')'
WHEN = '|'.join((
    f'this time (?:tomorrow|on {DAY})', f'(?:yesterday|tomorrow)(?: {PART})?', 'today', 'tonight', '(?:right )?now', 'at the moment',
    f'(?:last|next|this|every) (?:{DAY}|{MONTH}|{PART}|{SEASON}|day|week|weekend|month|year)',
    f'on {DAY}s?(?: {PART}s?)?', f'in (?:the )?(?:{PART}|{SEASON})s?', f'in {MONTH}',
    f"at (?:{HOUR}(?: o'clock)?|night)", f'by (?:{DAY}|{MONTH}|{HOUR}|{SEASON}|then)',
    '(?:an?|a few|' + '|'.join(NUMBERS) + ') (?:minute|hour|day|week|month|year)s? ago'))
LAST = re.compile(rf'(?P<rest>[^,.?!]+?) (?P<when>{WHEN})[.!]?', re.I)
FIRST = re.compile(rf'(?P<when>{WHEN}),? (?P<rest>[^,.?!]+)[.!]?', re.I)
# With a second clause the same words may belong to either one, and moving them would change the meaning.
CLAUSE = re.compile(r"\b(?:that|if|when|while|because|who|whose|which|where|what|why|how|whether|before|after|until|unless|"
                    r"although|though|despite|spite|so|and|but|or|than|as|since|it was|sa(?:y|ys|id)|t(?:ell|ells|old)|ask(?:s|ed)?|"
                    r"think|thinks|thought|hope|hoped|kn(?:ow|ows|ew)|believed?|wish|rather|remember(?:s|ed)?|regret(?:s|ted)?|"
                    r"seems?|seemed|suggest(?:s|ed)?|promised?|den(?:y|ies|ied)|admit(?:s|ted)?|not only|hardly|rarely|"
                    r"never have|only|provided|long|condition)\b"
                    # The time phrase completes these, as in `Yesterday was Monday` or `the end of this month`.
                    r"|^(?:am|is|are|was|were)\b|\b(?:am|is|are|was|were|of|at|in|on|for|to|by|this time)$", re.I)


def moved(sentence):
    """The same statement with its time phrase at the other end, or nothing."""
    match = LAST.fullmatch(sentence.strip()) or FIRST.fullmatch(sentence.strip())
    if not match or CLAUSE.search(match['rest']):
        return []
    rest, when = match['rest'], match['when']
    return [rest + ' ' + when if match.re is FIRST else when + ' ' + rest]


def matches(actual, expected):
    return len(actual)==len(expected) and all(equivalent(a,b) for a,b in zip(actual,expected))


UNCERTAIN = 'Этой формулировки нет в списке проверенных вариантов. Сверь смысл с примером. Такую попытку не считаем ошибкой.'


def evaluate(task,text):
    actual=forms(text)
    pairs=[(v,a) for a in task['variants'] for v in (a, *(moved(a) if task['kind']=='write' else ()))]
    accepted,origins=[v for v,_ in pairs],[a for _,a in pairs]
    targets=[forms(a) for a in accepted]
    ok = (text == task['answer'] if task['kind']=='choice' else any(matches(actual,t) for t in targets))
    result=dict(correct=ok,example=task['example'],why=task['why'])
    if 'topic' in task:
        result['topic']=task['topic']
    if ok and task['id'].startswith('B216_') and task['kind']=='write' and task['stage']!='recall':
        # In this lesson commas determine which people or things are meant.
        # Locations count by token, after expanding ordinary contractions.
        def commas(sentence):
            return [len(forms(sentence[:m.start()])) for m in re.finditer(',',sentence)]
        if not any(matches(actual,t) and commas(text)==commas(v)
                   for v,t in zip(accepted,targets)):
            result.update(correct=False,why='Слова подходят. Проверь запятые вокруг описания. Если оно поясняет, кто это, отдели его. Если без него нельзя понять, о ком речь, оставь без запятых.',tip=task['why'])
            return result
    if ok:
        return result
    if task['kind']!='write':
        return result
    if not actual:
        raise ValueError("Напиши фразу на английском.")
    nearest,reasons=mistakes.find(actual,targets,words(spelled(text)),forms(task.get('focus','')))
    if not reasons:
        result['uncertain']=True
    say=reasons[:2]
    if len(reasons)>2:
        say.append('Есть и другие отличия, сравни с примером.')
    # The example may use other words. The learner needs a good sentence closest to the answer.
    model=origins[nearest]
    if model!=task['example'] and 2*len(set(actual)&set(targets[nearest]))>=len(set(targets[nearest])):
        say.append(f'Самый близкий верный вариант «{model.rstrip(".")}».')
    if not reasons:
        say.append(UNCERTAIN)
    result.update(why=' '.join(say),tip=task['why'])
    return result


@dataclass
class Material:
    guide: dict
    tasks: list
    reviews: list
    check: object = evaluate
    tests: list = field(default_factory=list)


def choice(key,source,a,b):
    """One gap and three forms, in an order that stays the same for everybody."""
    answer=marked(source)
    options=[answer,a,b]
    if len(set(options))!=3 or not all(options):
        raise ValueError('Choice options must differ')
    Random(key).shuffle(options)
    return dict(kind='choice',prompt=MARK.sub('___',source),options=options,
                answer=answer,example=plain(source),variants=[answer])


def focus(source):
    """The words of the model answer that the exercise is about."""
    return ' '.join(MARK.findall(source.split('~')[0]))


def translation(source):
    """The first variant is the model answer. Its focus must be marked."""
    variants=[plain(v) for v in source.split('~')]
    if not all(variants) or not MARK.search(source.split('~')[0]):
        raise ValueError('Expected a marked translation')
    return dict(kind='write',prompt='',options=[],answer=variants[0],example=variants[0],variants=variants,focus=focus(source))


def make_task(code,i,row,panels,scene):
    key=f'{code}_{i:02d}'
    kind='choice' if i<3 else 'order' if i==3 else 'write'
    stage='guided' if i<4 else 'mixed' if i<8 else 'story' if i<10 else 'review'
    context,source,*extra=row
    if not context or not source:
        raise ValueError('Empty exercise')
    if kind=='choice':
        a,b,why=extra
        item=choice(key,source,a,b)
    elif kind=='order':
        if extra:
            raise ValueError('Unexpected fields in order task')
        parts=[plain(x) for x in re.split(r'\s+/\s+',source)]
        if not 3<=len(parts)<=6 or not all(parts):
            raise ValueError('Expected 3–6 parts')
        options=parts.copy()
        Random(key).shuffle(options)
        if options==parts:
            options=parts[1:]+parts[:1]
        answer=' '.join(parts)
        item=dict(kind=kind,prompt='',options=options,answer=answer,example=answer,variants=[answer])
        why='Сравни порядок частей. '+' → '.join(parts)
    else:
        targets=[plain(v) for v in source.split('~')]
        if len(extra)!=(2 if stage=='story' else 1) or not all(extra):
            raise ValueError('A translation needs its own explanation')
        item=dict(kind=kind,prompt='',options=[],answer=targets[0],example=targets[0],variants=targets,focus=focus(source))
        why=extra[0]
    task=dict(item,id=key,stage=stage,context=context,why=why,
              skill='transfer' if i in (6,7,8,9) else 'meaning' if i<3 else 'time')
    if stage=='guided':
        task['hint']=' '.join(p['rule'] for p in panels)
    if stage=='story':
        task['scene']=scene+'\n— '+extra[1]+'\n— …'
    return task


def circle_task(code, i, row):
    """A translation of the second circle. A fourth field names the earlier lesson it brings back."""
    context, source, why, *earlier = row
    if not context or not why or len(earlier) > 1:
        raise ValueError('Incomplete translation in the second circle')
    order = list(KEYS)
    if earlier and (earlier[0] not in order or order.index(earlier[0]) >= order.index(code)):
        raise ValueError(f'{earlier[0]} is not an earlier lesson')
    task = dict(translation(source), id=f'{code}_c{i}', stage='recall' if earlier else 'circle', context=context,
                skill='circle', why=why)
    if earlier:
        task['origin'] = earlier[0]
        # Shown with the answer, because before it the name would give the form away.
        task['topic'] = '{} · Урок {} · {}'.format(earlier[0][:2], int(earlier[0][2:]), PLAN[KEYS[earlier[0]]]['title'])
    return task


def test_task(code, i, row):
    """A question of the unit test. The first one contrasts neighbouring topics, the second is a translation."""
    context, source, *wrong, why = row
    if not context or not why or len(wrong) != (2 if i == 1 else 0):
        raise ValueError('Incomplete question')
    key = f'{code}_t{i}'
    return dict(choice(key, source, *wrong) if wrong else translation(source),
                id=key, stage='test', skill='test', context=context, why=why)


def exercises(folder, level, size, build):
    """Extra exercises that lie apart from the lessons: a line with the code, then the rows."""
    result = {}
    code = None
    for line in (ROOT / folder / (level + '.txt')).read_text('utf-8-sig').splitlines():
        if not line.strip():
            continue
        if line.startswith('@'):
            code = line[1:].strip()
            if code in result or code[:2] != level:
                raise ValueError('Invalid lesson ID ' + code)
            result[code] = []
            continue
        try:
            result[code].append(build(code, len(result[code]) + 1, [x.strip() for x in line.split('|')]))
        except (KeyError, ValueError) as exc:
            raise ValueError(f'{folder} of {code}, {line!r}: {exc}') from exc
    codes = [item['code'] for item in PLAN.values() if item['level'] == level]
    if list(result) != codes or any(len(tasks) != size for tasks in result.values()):
        raise ValueError(f'{folder}: expected {size} exercises for each of {codes}')
    return result


@lru_cache(maxsize=4)
def circles(level):
    """Six more translations for every lesson, kept apart from the original exercises."""
    return exercises('circle', level, CIRCLE, circle_task)


@lru_cache(maxsize=4)
def tests(level):
    """Two new questions for every lesson. They appear only in the test of its unit."""
    return exercises('test', level, 2, test_task)


def pilot_check(task, text):
    return evaluate(task, text) if 'variants' in task else remember_tasks.check(task, text)


def content(rows):
    if len(rows)!=27:
        raise ValueError(f'Expected 27 rows, got {len(rows)}')
    code,scene,setup=rows[0]
    code=code[1:]
    panels=[]
    for i in (1,4):
        title,rule,detail=rows[i]
        examples=[]
        for label,english,ru,note in rows[i+1:i+3]:
            marked(english)
            examples.append(dict(label=label,english=english,ru=ru,note=note))
        panels.append(dict(title=title,rule=rule,detail=detail,examples=examples))
    tasks=[]
    for n,row in enumerate(rows[7:]):
        try:
            tasks.append(make_task(code,n,row,panels,scene))
        except ValueError as exc:
            raise ValueError(f'exercise {n+1} {row!r}: {exc}') from exc
    return Material(dict(scene=scene,setup=setup,panels=panels),tasks[:10],
                    [tasks[i:i+2] for i in range(10,20,2)])


def sections(level):
    rows=defaultdict(list)
    for s in (ROOT/(level+'.txt')).read_text('utf-8-sig').splitlines():
        if not s.strip():
            continue
        fields=[x.strip() for x in s.lstrip('\ufeff').split('|')]
        if fields[0].startswith('@'):
            key=fields[0][1:]
            if key not in PLAN or key[:2]!=level or key in rows:
                raise ValueError('Invalid lesson ID '+key)
        rows[key].append(fields)
    return rows


@lru_cache(maxsize=4)
def load_level(level):
    rows=sections(level)
    result={}
    for key in (k for k,v in PLAN.items() if v['level']==level):
        if key==PILOT:
            result[key]=Material({},remember_tasks.TASKS+circles(level)[PLAN[key]['code']],remember_tasks.REVIEWS,pilot_check)
            continue
        try:
            result[key]=content(rows[key])
            result[key].tasks.extend(circles(level)[key])
        except (KeyError,ValueError) as exc:
            raise ValueError(f'Invalid lesson {key} — {exc}') from exc
    for key,book in result.items():
        book.tests=tests(level)[PLAN[key]['code']]
    return result


def material(key):
    return load_level(PLAN[key]['level'])[key]
