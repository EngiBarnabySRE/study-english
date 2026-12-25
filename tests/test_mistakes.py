import unittest

from service import coursebook as book, mistakes


def question(code):
    key = next(key for key, item in book.PLAN.items() if item['code'] == code)
    return next(t for t in book.material(key).tests if t['kind'] == 'write')


# The code of a lesson, a wrong answer to its test and the words that must be in the reason.
WRONG = (
    ('A101', 'My mum is doctor, and she is at work now.', 'артикль'),
    ('A101', 'My mum a doctor, and she is at work now.', 'не хватает is'),
    ('A102', "They don't at school. Are they at the stadium?", 'Вместо do здесь нужно are'),
    ('A103', 'This is a apple, and these are pears.', 'первый звук'),
    ('A103', 'This is an apple, and this are pears.', 'Сравни this и these'),
    ('A106', 'Dad make breakfast on Saturdays, and we wash the dishes.', 'Вместо make здесь нужно makes'),
    ('A106', 'My father make breakfast on Saturdays, and we do the dishes.', 'Вместо make здесь нужно makes'),
    ('A107', "He doesn't eat fish. What he eats?", 'Вместо eats здесь нужно does he eat'),
    ('A107', "He doesn't eats fish. What does he eat?", 'Вместо does not eats здесь нужно does not eat'),
    ('A108', 'She never is late, but she often forgets her keys.', 'порядок'),
    ('A110', 'I usually go to work by bus, but today I walk.', 'Вместо walk здесь нужно am walking'),
    ('A113', "I can't to swim, but I can ride a bike.", 'Вместо can not to swim здесь нужно can not swim'),
    ('A114', 'This hotel is more cheap, but the rooms are smaller.', 'Вместо more cheap здесь нужно cheaper'),
    ('A117', 'I losed my phone two days ago, and I found it yesterday.', 'Вместо losed здесь нужно lost'),
    ('A118', "She didn't came. Was she ill?", 'Вместо did not came здесь нужно did not come'),
    ('A209', "You must wear a helmet, but you mustn't wear gloves.", 'запрет'),
    ('A214', 'I have already bought the tickets. I have bought them yesterday.', 'Вместо have bought здесь нужно bought'),
    ('A215', 'She works here since May, and I have worked here for three years.', 'Вместо works здесь нужно has worked'),
    ('A216', 'Where are your glasses? Put on them.', 'порядок'),
    ('A218', "I enjoy to swim, but I don't want to get up at six.", 'Вместо to swim здесь нужно swimming'),
    ('A219', "If I won't catch the bus, I'll take a taxi.", 'После if'),
    ('A220', "As soon as I will finish the report, I'll send it to you.", 'После as soon as'),
    ('A223', "Who are you waiting for? I'm waiting the doctor.", 'не хватает for'),
    ('B110', "If I would have a car, I wouldn't take the bus.", 'После if'),
    ('B113', 'He said that he will call me the next day.', 'would'),
    ('B116', "Thank you for helping me. I'm not used to work alone.", 'Вместо work здесь нужно working'),
    ('B120', 'If you would have called, I would have met you at the station.', 'После if'),
    ('B203', 'By June we will live here for ten years.', 'Вместо will live здесь нужно will have lived'),
    ('B224', 'Not only he found the mistake, but he also corrected it.', 'Вместо found здесь нужно did he find'),
    ('B228', "I have read all of these books, but I didn't like none of them.", 'Отрицание уже есть'),
)
# Good translations that are not on the list. The learner decides about them.
OPEN = (
    ('A101', 'My mother works as a doctor, and she is at work right now.'),
    ('A103', "It's an apple, and those are pears over there."),
    ('A113', "I don't know how to swim, but I can ride a bike."),
    ('A116', 'It was cold yesterday, so we stayed at home.'),
    ('A202', "Whose bike is that? It belongs to my brother, and I've left mine at home."),
    ('A206', 'We usually live in the city, but we are spending this summer at my aunt’s house.'),
    ('A217', 'I sent her the pictures, and she showed her parents all of them.'),
    ('A226', 'Our house stands between a park and a river, with a small garden behind it.'),
    ('B116', "Thanks for your help. I'm not used to working on my own."),
    ('B119', "You weren't supposed to tell him. You could have asked me first."),
    ('B201', 'The roads were wet after a whole night of rain.'),
    ('B209', 'We painted the walls ourselves, but professionals replaced the windows.'),
)


class MistakesTest(unittest.TestCase):
    def test_ordinary_mistakes_are_wrong_and_have_a_reason(self):
        for code, text, words in WRONG:
            with self.subTest(text=text):
                result = book.evaluate(question(code), text)
                self.assertFalse(result['correct'])
                self.assertNotIn('uncertain', result)
                self.assertIn(words, result['why'])
                self.assertTrue(result['tip'])
                self.assertNotRegex(result['why'], r'#|[:;]')

    def test_another_wording_is_never_called_wrong(self):
        for code, text in OPEN:
            with self.subTest(text=text):
                result = book.evaluate(question(code), text)
                self.assertFalse(result['correct'])
                self.assertIs(result.get('uncertain'), True, result['why'])
                self.assertIn(book.UNCERTAIN, result['why'])

    def test_the_nearest_good_sentence_is_shown(self):
        task = question('A106')
        near = book.evaluate(task, 'My father cook breakfast on Saturdays, and we wash the dishes.')
        self.assertIn('Самый близкий верный вариант «My dad cooks breakfast on Saturdays, and we wash the dishes».', near['why'])
        same = book.evaluate(task, 'Dad make breakfast on Saturdays, and we wash the dishes.')
        self.assertNotIn('вариант', same['why'])
        for text in ('I dunno', 'Something quite different here'):
            self.assertEqual(book.evaluate(task, text)['why'], book.UNCERTAIN)

    def test_a_listed_translation_without_its_line_is_rarely_called_wrong(self):
        """Every accepted translation in turn is taken off the list. The rest must not turn it into a mistake."""
        total = wrong = 0
        for key in book.PLAN:
            for task in book.material(key).tests:
                if task['kind'] != 'write':
                    continue
                self.assertTrue(task['focus'])
                sentences = [book.forms(v) for v in task['variants']]
                for text, own in zip(task['variants'], sentences):
                    self.assertTrue(book.evaluate(task, text)['correct'], text)
                    others = [due for due in sentences if not book.matches(own, due)]
                    if others:
                        total += 1
                        wrong += bool(mistakes.find(own, others, own, book.forms(task['focus']))[1])
        self.assertGreater(total, 300)
        self.assertLess(wrong / total, .07)

    def test_verb_forms(self):
        for word, head, form in (('makes', 'make', 's'), ('went', 'go', 'past'), ('gone', 'go', 'done'), ('making', 'make', 'ing'),
                                 ('stopped', 'stop', 'past'), ('studied', 'study', 'done'), ('buyed', 'buy', 'wrong')):
            self.assertIn((head, form), mistakes.readings(word))
        for words, head, valid in ((['she', 'has', 'gone'], 'go', True), (['she', 'has', 'went'], 'go', False),
                                   (['will', 'have', 'been', 'living'], 'live', True), (['does', 'she', 'likes'], 'like', False),
                                   (['must', 'to', 'go'], 'go', False), (['they', 'not', 'go'], 'go', False)):
            self.assertEqual(bool(mistakes.verb(words, len(words) - 1, head)[1]), valid, words)

    def test_a_noun_with_is(self):
        self.assertTrue(book.matches(book.forms("My phone's ringing."), book.forms('My phone is ringing.')))
        self.assertFalse(book.matches(book.forms("My sister's room."), book.forms('My sister is room.')))
        self.assertFalse(book.matches(book.forms("My sister's wedding."), book.forms('My sister is wedding.')))


if __name__ == '__main__':
    unittest.main()
