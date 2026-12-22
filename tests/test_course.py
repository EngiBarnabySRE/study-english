"""Curriculum invariants and per-user roll-forward from the original pilot."""
from contextlib import closing
from datetime import date, timedelta
import json
import sqlite3
import unittest
from unittest.mock import patch

from service import coursebook as book
from service.grammar import Grammar, StalePractice
from service.grammar_lesson import DetailedLesson
from service.remember_tasks import public


SIZES = dict(A1=20, A2=30, B1=25, B2=30)


class CourseTest(unittest.TestCase):
    def test_authored_coverage_and_keys(self):
        self.assertEqual([x["code"] for x in book.PLAN.values()],
                         [f'{level}{i:02d}' for level,size in SIZES.items() for i in range(1,size+1)])
        seen=set()
        for level in book.LEVELS:
            groups=[v['unit'] for v in book.PLAN.values() if v['level']==level]
            self.assertEqual({groups.count(k) for k in groups}, {5})
        for key in book.PLAN:
            with self.subTest(key=key):
                material=book.material(key)
                if key!=book.PILOT:
                    self.assertEqual(len(material.guide['panels']),2)
                    for panel in material.guide['panels']:
                        first,second=panel['examples']
                        self.assertNotEqual(first['english'],second['english'])
                        self.assertNotEqual(first['label'],second['label'])
                        self.assertTrue(panel['rule'] and panel['detail'])
                self.assertEqual([t['kind'] for t in material.tasks], ['choice']*3+['order']+['write']*12)
                self.assertEqual([t['stage'] in ('circle','recall') for t in material.tasks], [False]*10+[True]*6)
                self.assertEqual([len(r) for r in material.reviews], [2]*5)
                for t in material.tasks+sum(material.reviews,[]):
                    self.assertNotIn(t['id'],seen)
                    seen.add(t['id'])
                    self.assertFalse({'answer','variants','example','why','correct'}.intersection(public(t)))
                    self.assertTrue(t['why'])
                    if t['kind']=='choice':
                        self.assertEqual(t['prompt'].count('___'),1)
                        self.assertEqual(sum(material.check(t,o)['correct'] for o in t['options']),1)
                    for variant in t.get('variants',[t['answer']]):
                        self.assertTrue(material.check(t,variant)['correct'],(key,t['id'],variant))
                    if t['stage']=='story':
                        self.assertEqual(t['scene'].count('…'),1)
                        self.assertNotIn('Сверь время, участников',t['why'])
        self.assertEqual(len(seen),2730)

    def test_detailed_theory_in_every_lesson(self):
        with closing(sqlite3.connect(':memory:')) as db:
            grammar = Grammar(db)
            for key in book.PLAN:
                with self.subTest(key=key):
                    response = grammar('course_guide', key)
                    self.assertFalse(response['progress']['started'])
                    guide = response['guide']
                    theory = guide['theory']
                    sections = theory['sections']
                    self.assertGreaterEqual(len(sections), 4)
                    blocks = [block for s in sections for block in s['blocks']]
                    examples = [b for b in blocks if isinstance(b, dict) and 'english' in b]
                    self.assertGreaterEqual(len(examples), 4)
                    self.assertTrue(all(x['ru'] and x['note'] for x in examples))
                    check = theory['check']
                    self.assertTrue(check['prompt'] and check['note'])
                    material = book.material(key)
                    tasks = material.tasks + sum(material.reviews, [])
                    answers = {tuple(book.forms(variant)) for t in tasks
                               for variant in t.get('variants', [t['answer']])}
                    for row in examples + [check]:
                        self.assertTrue(book.marked(row['english']))
                        self.assertNotIn(tuple(book.forms(book.plain(row['english']))), answers)
                    # English quoted in tables, steps and prose must not give answers away either.
                    # A choice fills a gap with a form such as `will have to`, which is the topic itself.
                    sentences = {tuple(book.forms(variant)) for t in tasks if t['kind'] != 'choice'
                                 for variant in t.get('variants', [t['answer']])}
                    for phrase in book.PHRASE.findall(json.dumps(blocks, ensure_ascii=False)):
                        self.assertNotIn(tuple(book.forms(book.plain(phrase))), sentences, phrase)
                    self.assertNotIn(check['prompt'], [t.get('prompt') for t in tasks])
                    self.assertNotIn('theory', material.guide)

    def test_invalid_theory_cannot_hide_a_lesson_or_its_answer(self):
        rows = ['@A101', '# Место', 'Где вы?', 'We [are] here.|Мы здесь.|С we ставь are.',
                '?Вы здесь?|[Are] you here?|Глагол перед you.']
        self.assertEqual(book.parse_theory(rows, ['A101'])['A101']['check']['prompt'], 'Вы здесь?')
        for invalid in (rows[:-1], rows + rows, rows + ['После ответа'], rows[:2] + rows[4:],
                        rows[:2] + rows[1:], rows[:3] + ['No focus.|Текст|Разбор'] + rows[4:],
                        rows[:-1] + ['?Вопрос|[Are] [you] here?|Пояснение']):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                book.parse_theory(invalid, ['A101'])
        with self.assertRaises(ValueError):
            book.parse_theory(rows, ['A101', 'A102'])

    def test_theory_tables_steps_and_callouts(self):
        rows = ['@A101', '# Форма', 'После `I` стоит **одна** форма.',
                '|Кто|Форма|', '||`[am]`|', '|она|`she [is]`|', '!Тест|Подставь `she`.',
                '## Алгоритм', '1. Назови человека.', '2. Поставь `be`.',
                '?Вы здесь?|[Are] you here?|Глагол перед you.']
        step, summary = book.parse_theory(rows, ['A101'])['A101']['sections']
        self.assertEqual(step['blocks'][1:], [
            dict(head=['Кто', 'Форма'], rows=[['', '`[am]`'], ['она', '`she [is]`']]),
            dict(label='Тест', text='Подставь `she`.')])
        self.assertNotIn('summary', step)
        self.assertTrue(summary['summary'])
        self.assertEqual(summary['blocks'], [dict(steps=['Назови человека.', 'Поставь `be`.'])])
        broken = {2: ['После `I стоит', 'Одна **форма', 'Форма [am]', 'Форма `[am`'],
                  4: ['|она|', '|она|`is`|ещё|', '|она|`is`'],
                  6: ['!Тест', '!|Текст', '!Тест|'],
                  7: ['### Алгоритм', '##', '# Форма'],
                  9: ['3. Поставь `be`.']}
        for n, lines in broken.items():
            for line in lines:
                with self.subTest(line=line), self.assertRaises(ValueError):
                    book.parse_theory(rows[:n] + [line] + rows[n+1:], ['A101'])
        for invalid in (rows[:4] + rows[6:], rows[:-1] + ['# Ещё шаг', 'Текст'] + rows[-1:]):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                book.parse_theory(invalid, ['A101'])

    def test_all_lessons_through_real_queue(self):
        with closing(sqlite3.connect(':memory:')) as db, patch('service.grammar.today') as day:
            g=Grammar(db)
            origin=date(2027,1,1)
            for key in book.PLAN:
                with self.subTest(key=key):
                    material=book.material(key)
                    stamp=origin
                    day.return_value=origin.isoformat()
                    item=g('course_guide',key)
                    self.assertFalse(item['progress']['started'])
                    for i,tasks in enumerate([material.tasks]+material.reviews):
                        if i:
                            stamp+=timedelta(days=(1,3,7,14,30)[i-1])
                            day.return_value=stamp.isoformat()
                        state=g('lesson_review' if i else 'lesson',key)
                        for task in tasks:
                            self.assertEqual(state['task']['id'],task['id'])
                            answer=g('lesson_answer',key,state['token'],text=task['answer'])
                            self.assertTrue(answer['result']['correct'])
                            state=g('lesson_next',key,answer['token'])
                        self.assertTrue(state['done'])
                        self.assertEqual(state['step'],i)
                    self.assertIsNone(state['due'])
                    self.assertEqual(state['errors'],0)
            result=g('course_index','index')
            self.assertEqual(result['solved'],105)
            self.assertEqual(result['due'],0)
            self.assertEqual(db.execute('select count(*) from grammar_lesson_attempts').fetchone()[0],2730)

    def test_old_pilot_other_account_and_out_of_order(self):
        with closing(sqlite3.connect(':memory:')) as db, closing(sqlite3.connect(':memory:')) as other:
            g,h=Grammar(db),Grammar(other)
            pilot=g("lesson",book.PILOT)
            self.assertEqual(g("course_index","index")['next'],book.PILOT)
            a=g('lesson','A101')
            b=g('lesson','B220')
            self.assertEqual(g('lesson',book.PILOT),pilot)
            with self.assertRaises(StalePractice):
                g('lesson_answer','B220',a['token'],text=b['task']['options'][0])
            with self.assertRaises(ValueError):
                g('course_guide','A999')
            self.assertEqual(h('course_index','index')['next'],'A101')
            self.assertFalse(h('course_guide','B220')['progress']['started'])
            self.assertEqual(g('lesson','A101'),a)
            token=g('lesson_answer','B220',b['token'],text=b['task']['options'][0])['token']
            self.assertEqual(g('course_index','index')['next'],'B220')
            self.assertEqual(Grammar(db)('lesson','B220')['token'],token)
            self.assertEqual(g('lesson',book.PILOT),pilot)

    def test_second_circle_brings_back_earlier_lessons(self):
        order=[x['code'] for x in book.PLAN.values()]
        translations=set()
        for level in book.LEVELS:
            for code,tasks in book.circles(level).items():
                with self.subTest(code=code):
                    self.assertEqual([t['stage'] for t in tasks],
                                     ['circle']*6 if code==order[0] else ['circle']*4+['recall']*2)
                    for t in tasks:
                        self.assertTrue(t['id'].startswith(code+'_c'))
                        self.assertNotIn(tuple(book.forms(t['answer'])),translations)
                        translations.add(tuple(book.forms(t['answer'])))
        row=['Я дома.','I [am] at home.','После I нужен am.','A101']
        self.assertEqual(book.circle_task('A102',5,row)['stage'],'recall')
        for invalid in (row[:2]+['','A101'],row[:3]+['A102'],row[:3]+['A999'],[row[0],'I am at home.',row[2]],row+['A101']):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                book.circle_task('A102',5,invalid)

    def test_unfinished_ten_task_lesson_continues(self):
        with closing(sqlite3.connect(':memory:')) as db:
            g=Grammar(db)
            token=g('lesson','A101')['token']
            state=json.loads(db.execute('select state from grammar_lesson_session').fetchone()[0])
            state['queue']=state['queue'][:10]
            state['base']=10
            with db:
                db.execute('update grammar_lesson_session set state=?',(json.dumps(state),))
            for i,task in enumerate(book.material('A101').tasks[:10]):
                answer=g('lesson_answer','A101',token,text=task['answer'])
                self.assertEqual((answer['index'],answer['total']),(i,10))
                token=g('lesson_next','A101',answer['token'])['token']
            self.assertTrue(g('lesson','A101')['done'])
            self.assertEqual(g('lesson_restart','A101',token)['total'],book.LESSON)

    def test_time_phrase_may_stand_first_or_last(self):
        self.assertEqual(book.moved('I called you an hour ago.'),['an hour ago I called you'])
        self.assertEqual(book.moved('By May I will have left.'),['I will have left By May'])
        # The time belongs to one of two clauses, or the sentence doesn't stand without it.
        for sentence in ('He said he was busy yesterday.','Call me if you come on Monday.','Yesterday was Monday.',
                         "We'll meet at the end of this month.",'My birthday is in April.','Were you here yesterday?',
                         'I went home, and she called at six.'):
            with self.subTest(sentence=sentence):
                self.assertEqual(book.moved(sentence),[])
        m=book.material('A108')
        task=next(t for t in m.tasks if t['answer']=='We start at six.')
        for answer in ('At six we start.',"At 6, we start.","We start at six o'clock."):
            self.assertTrue(m.check(task,answer)['correct'],answer)
        for answer in ('We start in six.','Six we start at.','We at six start.'):
            self.assertFalse(m.check(task,answer)['correct'],answer)

    def test_interchangeable_words(self):
        same=(('Everybody phoned at 6.','Everyone called at six.'),('No one is here.','Nobody is here.'),
              ("I'll phone you.",'I will call you.'),('The center is grey.','The centre is gray.'),
              ('We took a cab to the store.','We took a taxi to the shop.'),('I realised it.','I realized it.'))
        for x,y in same:
            with self.subTest(x=x):
                self.assertTrue(book.matches(book.forms(x),book.forms(y)))
        for x,y in (('My phone is here.','My call is here.'),('Anyone came.','Someone came.'),('I called.','I call.'),
                    ('He is an artist.','He is one artist.')):
            with self.subTest(x=x):
                self.assertFalse(book.matches(book.forms(x),book.forms(y)))

    def test_translation_typography_and_uncertainty(self):
        m=book.material('A101')
        self.assertTrue(m.check(m.tasks[4],"  I’m ready! ")['correct'])
        self.assertFalse(m.check(m.tasks[4],"I ready.")['correct'])
        self.assertTrue(m.check(m.tasks[4],"I'm all set.")['uncertain'])
        self.assertFalse(book.matches(book.forms("sister's"),book.forms("sisters'")))
        self.assertFalse(book.matches(book.forms("We're"),book.forms("were")))
        self.assertFalse(book.matches(book.forms("can't"),book.forms("can")))
        self.assertFalse(book.matches(book.forms("I would"),book.forms("I had")))
