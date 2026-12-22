"""Authored curriculum. Keep answer keys and unapplied reviews on the server."""
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from random import Random
import re
import unicodedata

from . import remember_tasks

ROOT = Path(__file__).with_name("course")
PILOT = 'remember_forms'
LEVELS = ('A1', 'A2', 'B1', 'B2')


def plan():
    items = {}
    for line in (ROOT / 'plan.txt').read_text('utf-8-sig').splitlines():
        if not line.strip():
            continue
        first, name, focus = [s.strip() for s in line.split('|')]
        if first.startswith('#'):
            level, unit, goal = first[1:].strip(), name, focus
            continue
        key = PILOT if first == 'B212' else first
        if not first.startswith(level) or key in items:
            raise ValueError(line)
        items[key] = dict(code=first,key=key,level=level,unit=unit,goal=goal,title=name,focus=focus)
    return items


PLAN = plan()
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


def forms(text):
    """Expand contractions, keeping ambiguous auxiliaries distinct."""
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
    text = re.sub(r"\b(neighb|fav|col|lab)our", r"\1or", text)
    text = re.sub(r'\btravell(ed|ing)\b', r'travel\1', text)
    return re.findall(r"#[ds]|\w+(?:'\w+)*'?", text.replace('café','cafe'))


def equivalent(x, y):
    return (x==y or (x=='#d' and y in ('had','would')) or (y=='#d' and x in ('had','would'))
            or (x=='#s' and y in ('has','is')) or (y=='#s' and x in ('has','is')))


def matches(actual, expected):
    return len(actual)==len(expected) and all(equivalent(a,b) for a,b in zip(actual,expected))


def diagnose(actual, expected):
    if matches([x for x in actual if x!='not'],[x for x in expected if x!='not']) and actual.count('not')!=expected.count('not'):
        return 'Проверь отрицание. В ответе пропало «не».' if 'not' in expected else 'В ответе появилось отрицание, и смысл изменился.'
    for pos,word in enumerate(expected):
        if word in ('am','are','is','was','were','a','an','the','to','been','do','does','did','have','has','had','be') and matches(actual,expected[:pos]+expected[pos+1:]):
            if word in ('a','an','the'):
                return f'Проверь артикль перед существительным. В образце здесь стоит {word}.'
            if word=='to':
                return 'Проверь место, где в образце стоит to. В твоём варианте эта часть пропущена.'
            if word in ('am','are','is','was','were','be','been'):
                return f'Проверь, есть ли в предложении нужная форма be. Здесь подходит {word}.'
            return f'Проверь глагольную форму. В образце есть ещё {word}.'
        if pos>=len(actual) or not matches(actual[:pos]+actual[pos+1:],expected[:pos]+expected[pos+1:]):
            continue
        wrong=actual[pos]
        if equivalent(word,wrong):
            continue
        if any(word in group and wrong in group for group in (
                ('am','are','is','was','were','be','been','being'),('do','did','does'),('have','had','has'),
                ('they','their','them'),('he','him','his'),('we','us','our'),('she','her','hers'),('a','an'))):
            if word in ('a','an'):
                return 'Проверь первый звук после артикля. Перед гласным звуком нужен an, перед согласным — a.'
            return f'Сравни формы {wrong} и {word}. Проверь, кто участвует в действии и когда оно происходит.'
        if pos and expected[pos-1] in ('did','does','do','can','could','must','should','will','would') and wrong in (word+'s',word+'es',word+'ed'):
            return f'После {expected[pos-1]} нужна начальная форма {word}. Проверь окончание глагола.'
    return ''


def evaluate(task,text):
    actual=forms(text)
    targets=[forms(a) for a in task['variants']]
    ok = (text == task['answer'] if task['kind']=='choice' else any(matches(actual,t) for t in targets))
    result=dict(correct=ok,example=task['example'],why=task['why'])
    if ok and task['id'].startswith('B216_') and task['kind']=='write':
        # In this lesson commas determine which people or things are meant.
        # Locations count by token, after expanding ordinary contractions.
        def commas(sentence):
            return [len(forms(sentence[:m.start()])) for m in re.finditer(',',sentence)]
        if not any(matches(actual,t) and commas(text)==commas(v)
                   for v,t in zip(task['variants'],targets)):
            result.update(correct=False,why='Слова подходят. Проверь запятые вокруг описания. Если оно поясняет, кто это, отдели его. Если без него нельзя понять, о ком речь, оставь без запятых.',tip=task['why'])
            return result
    if ok:
        return result
    if task['kind']!='write':
        return result
    if not actual:
        raise ValueError("Напиши фразу на английском.")
    reason=diagnose(actual,targets[0])
    if not reason:
        result['uncertain']=True
        reason='Этой формулировки нет в списке проверенных вариантов. Сверь смысл с примером. Такую попытку не считаем ошибкой.'
    result.update(why=reason,tip=task['why'])
    return result


@dataclass
class Material:
    guide: dict
    tasks: list
    reviews: list
    check: object = evaluate


def make_task(code,i,row,panels,scene):
    key=f'{code}_{i:02d}'
    kind='choice' if i<3 else 'order' if i==3 else 'write'
    stage='guided' if i<4 else 'mixed' if i<8 else 'story' if i<10 else 'review'
    rng=Random(key)
    context,source,*extra=row
    if not context or not source:
        raise ValueError('Empty exercise')
    options,prompt=[],''
    targets=[plain(v) for v in source.split('~')]
    if kind=='choice':
        a,b,why=extra
        answer=marked(source)
        targets=[answer]
        options=[answer,a,b]
        if len(set(options))!=3 or not all(options):
            raise ValueError('Choice options must differ')
        rng.shuffle(options)
        prompt=MARK.sub('___',source)
        example=plain(source)
    elif kind=='order':
        if extra:
            raise ValueError('Unexpected fields in order task')
        parts=[plain(x) for x in re.split(r'\s+/\s+',source)]
        if not 3<=len(parts)<=6 or not all(parts):
            raise ValueError('Expected 3–6 parts')
        options=parts.copy()
        rng.shuffle(options)
        if options==parts:
            options=parts[1:]+parts[:1]
        example=answer=' '.join(parts)
        targets=[answer]
        why='Сравни порядок частей. '+' → '.join(parts)
    else:
        answer=example=targets[0]
        if (stage=='story' and len(extra)!=2) or (stage!='story' and len(extra)>1):
            raise ValueError('Unexpected fields in translation')
        focus=MARK.findall(source.split('~')[0])
        why=extra[0] if extra else ''
        if not why:
            why=('В образце обрати внимание на «'+' … '.join(focus)+'». ' if focus else '')+'Сверь время, участников и смысл всей фразы.'
    task=dict(id=key,kind=kind,stage=stage,context=context,prompt=prompt,options=options,
              skill='transfer' if i in (6,7,8,9) else 'meaning' if i<3 else 'time',
              answer=answer,example=example,why=why,variants=targets)
    if stage=='guided':
        task['hint']=' '.join(p['rule'] for p in panels)
    if stage=='story':
        task['scene']=scene+'\n— '+extra[1]+'\n— …'
    return task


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
            result[key]=Material({},remember_tasks.TASKS,remember_tasks.REVIEWS,remember_tasks.check)
            continue
        try:
            result[key]=content(rows[key])
        except (KeyError,ValueError) as exc:
            raise ValueError(f'Invalid lesson {key} — {exc}') from exc
    return result


def material(key):
    return load_level(PLAN[key]['level'])[key]
