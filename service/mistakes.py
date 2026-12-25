"""Tell a grammar mistake from a wording that is not on the list.

The answer is compared with the nearest accepted translation. It is wrong when every difference between them is a wrong
form, a lost auxiliary, a wrong order and so on. Another choice of words, or another tense where both are possible,
is never called a mistake here, because the list of translations is not complete.
"""
from collections import namedtuple
from functools import lru_cache
import re

# The headword, the past and the participle.
VERBS = {line.split()[0]: line.split()[1:] for line in '''
be was/were been
become became become
begin began begun
bite bit bitten
blow blew blown
break broke broken
bring brought brought
bend bent bent
bet bet bet
build built built
buy bought bought
catch caught caught
choose chose chosen
come came come
cost cost cost
cut cut cut
deal dealt dealt
dig dug dug
do did done
draw drew drawn
drink drank drunk
drive drove driven
eat ate eaten
fall fell fallen
feed fed fed
feel felt felt
fight fought fought
find found found
fly flew flown
forget forgot forgotten
forgive forgave forgiven
freeze froze frozen
get got got/gotten
give gave given
go went gone
grow grew grown
hang hung hung
have had had
hear heard heard
hide hid hidden
hit hit hit
hold held held
hurt hurt hurt
keep kept kept
know knew known
lay laid laid
lead led led
leave left left
lend lent lent
let let let
lie lay lain
lose lost lost
make made made
mean meant meant
meet met met
pay paid paid
put put put
read read read
rebuild rebuilt rebuilt
rewrite rewrote rewritten
ride rode ridden
ring rang rung
rise rose risen
run ran run
say said said
see saw seen
sell sold sold
send sent sent
set set set
shake shook shaken
shine shone shone
show showed shown/showed
shoot shot shot
shut shut shut
sing sang sung
sit sat sat
sleep slept slept
speak spoke spoken
spend spent spent
stand stood stood
steal stole stolen
stick stuck stuck
sweep swept swept
swim swam swum
take took taken
teach taught taught
tear tore torn
tell told told
think thought thought
throw threw thrown
understand understood understood
wake woke woken
wear wore worn
win won won
write wrote written
'''.strip().splitlines()}
REGULAR = set('''
accept accuse act add advise agree allow annoy answer apologize appear argue arrange arrive ask attempt avoid await bake bark
believe belong board book bore borrow burn call cancel care carry change charge chat check choose clean climb close collect
compare complain concentrate confuse consider contain continue cook copy correct cost count crash create criticize cross cry
dance decide delay deliver deny depart describe destroy die disappear disappoint discuss dress drop dry earn embarrass end
enjoy enter escape excite exhaust exist expect explain fail fill finish fish fit fix focus follow force frighten gather graduate
happen hate heat help hike hope hurry imagine improve include inform insist inspect install instruct intend interest
interrupt introduce invite irritate join jump kiss knock land last laugh learn like listen live lock look love manage marry
matter melt memorize mention mind miss mix move need notice notify object offend offer open order own pack paint park pass
perform photograph pick plan plant play practice prefer prepare print promise protect provide pull push rain raise reach
realize receive recognize recommend refuse regret rehearse reject relax remember remind remove rent repair repeat replace
reply report reserve rest return review ring sail save scare seem select serve share shock shop shorten shout sign ski
smell smile smoke snore snow solve sound start stay stop store study submit succeed suggest suppose surprise switch talk
taste test text thank tidy tire touch train translate travel trust try turn use visit wait walk want warn wash waste watch
wish wonder work worry wrap yell
'''.split())
OTHER = {form: line.split()[0] for line in '''
good well better best
bad badly worse worst
far farther further farthest furthest
child children
man men
woman women
foot feet
tooth teeth
mouse mice
knife knives
life lives
wife wives
leaf leaves
shelf shelves
person people
one first
two second
three third
five fifth
nine ninth
twelve twelfth
do does
have has
go goes
'''.strip().splitlines() for form in line.split()[1:]}
PAST, PARTICIPLE = ({form: head for head, forms in VERBS.items() for form in forms[i].split('/')} for i in (0, 1))
ENDINGS = (('s', ('',), 's'), ('es', ('',), 's'), ('ies', ('y',), 's'), ('ed', ('', 'e'), 'ed'), ('ied', ('y',), 'ed'),
           ('ing', ('', 'e'), 'ing'), ('ying', ('ie',), 'ing'), ('er', ('', 'e'), ''), ('ier', ('y',), ''),
           ('est', ('', 'e'), ''), ('iest', ('y',), ''), ('ly', ('',), ''), ('ily', ('y',), ''), ('bly', ('ble',), ''),
           ('th', ('',), ''), ('ieth', ('y',), ''))

BE = set('am is are was were be been being'.split())
DO = set('do does did'.split())
HAVE = set('have has had'.split())
MODAL = set('will would can could may might must should shall'.split())
SHORT = {'#s', '#d'}
AUX = BE | DO | HAVE | MODAL | SHORT
ARTICLE = {'a', 'an', 'the'}
PREP = set('in on at to for of from with by about into onto since until during through across'.split())
PLACE = set('my your his her its our their the a an this that these those'.split())
PRONOUN = [set(group.split()) for group in ('i me my mine', 'you your yours', 'he him his', 'she her hers', 'it its',
                                            'we us our ours', 'they them their theirs')]
SUBJECT = set('i you he she it we they this that these those there who'.split())
OBJECT = set('it them him her me us you'.split())
FREQUENCY = set('always never often usually'.split())
ADVERB = FREQUENCY | set('not already just ever still also yet probably really only sometimes rarely now both all'.split())
PARTICLE = set('on off up down out away back in'.split())
# Both forms follow these verbs.
EITHER = set('like love hate prefer start begin continue'.split())
CHANGED = set('try stop remember forget regret mean'.split())
TIME = set('if when unless until before after while as soon once case whatever wherever whenever whoever'.split())
# What tells a habit from this moment. Without these words `he reads` and `he is reading` may both be right.
HABIT = set('usually often always never sometimes every rarely'.split())
NOW = set('now today tonight moment currently'.split())
STILL = set('be know like want need love hate believe belong own understand mean cost prefer agree matter contain'.split())
# The window broke, the window was broken.
BOTH_WAYS = set('change open close start stop break melt finish end sell'.split())
REPORT = set('say tell ask know think hope promise answer wonder'.split())
# Either word is possible in many sentences, so a swap alone says nothing about grammar.
FREE = {frozenset(pair.split()) for pair in (
    'at by|by near|over across|on onto|in into|to until|with by|about of').split('|')}
# Words that a learner mixes up. Only one of them fits the sentence.
MIXED = {frozenset(pair.split()) for pair in (
    'little few|for since|for during|so such|because so|too enough|make do|makes does|made did|making doing|say tell|says tells|'
    'said told|other another|others another|been gone|as like|which who|which whose|who whose').split('|')}
# Here the next word settles it, whatever the topic of the exercise is.
NUMBER = {frozenset(pair.split()) for pair in 'much many|this these|that those|then than'.split('|')}
NEGATIVE = {frozenset(pair.split()) for pair in (
    'nobody anybody|nobody somebody|nothing anything|nothing something|nowhere anywhere|none any|no any|never ever|'
    'neither either').split('|')}
DAYS = set('monday tuesday wednesday thursday friday saturday sunday'.split())
MONTHS = set('january february march april may june july august september october november december'.split())
SEASONS = set('spring summer autumn winter'.split())
PARTS = set('morning afternoon evening'.split())
FIXED = {'on': DAYS | {day + 's' for day in DAYS}, 'in': MONTHS | SEASONS, 'at': {'home', 'work', 'noon', 'midnight', 'night'}}
# These words often stand without an article.
BARE = DAYS | MONTHS | SEASONS | PARTS | set(
    'coffee tea water milk bread cheese salt sugar soup pizza juice beer wine food fruit fish meat chicken rice salad cake '
    'snow rain smoke ice fog traffic noise money time music news homework information advice furniture luggage help '
    'work class school stage town dinner lunch breakfast supper bed home church hospital university college prison night '
    'people children men women first last next piano guitar football tennis chess television english'.split())
WHOLE = {'all', 'both', 'half', 'inside', 'outside'}
SPAN = re.compile('(?:minute|hour|day|night|week|month|year|time|while|long|ages?)s?')
LOOSE = PARTS | {part + 's' for part in PARTS} | set('lot lots night weekend light nights weekends lights'.split())

# After `be` these are descriptions, not verbs, and after `get` a participle is one too.
REST = {'be', 'been', 'being', 'have'}
STATE = set('open close clean dry own like last correct live tidy welcome busy free'.split())
LINK = set('get feel seem look become sound stay keep'.split())
NEVER_VERB = LOOSE | SUBJECT | OBJECT | PLACE | ADVERB | PREP | BE | MODAL | SHORT | {'not'}

# At the start of a sentence they turn the order of words around.
FRONT = set('not only hardly rarely seldom never little neither so no'.split())
NO_TIME = {'to', 'ing', 'done', 'base'}

Change = namedtuple('Change', 'own due i j')
Verb = namedtuple('Verb', 'start asks time perfect going passive number')
Fault = namedtuple('Fault', 'at text sure')


@lru_cache(maxsize=None)
def readings(word):
    """Every headword the form may come from, with the form. A wrong guess does no harm, because it matches nothing."""
    word = re.sub(r"'s?$", '', word)
    found = {(word, 'base')}
    for table, form in ((PAST, 'past'), (PARTICIPLE, 'done'), (OTHER, 's' if word in ('does', 'has', 'goes') else '')):
        if word in table:
            found.add((table[word], form))
    for end, others, form in ENDINGS:
        stem = word[:-len(end)]
        if not word.endswith(end) or len(stem) < 2 or word.endswith('ss'):
            continue
        heads = {stem + other for other in others}
        if len(others) > 1 and len(stem) > 3 and stem[-1] == stem[-2]:
            heads.add(stem[:-1])
        for head in heads:
            # `buyed` is a form of `buy` that does not exist.
            for name in (('past', 'done') if form == 'ed' and head not in VERBS else ('wrong',) if form == 'ed' else (form,)):
                found.add((head, name))
    return frozenset(found)


def bases(word):
    return {head for head, _ in readings(word)}


def equivalent(x, y):
    return (x==y or (x=='#d' and y in ('had','would')) or (y=='#d' and x in ('had','would'))
            or (x=='#s' and y in ('has','is')) or (y=='#s' and x in ('has','is')))


def full(word, other=''):
    """A contraction as the word it stands for next to this one."""
    if word == '#d':
        return 'had' if other in HAVE | BE else 'would'
    if word == '#s':
        return 'has' if other in HAVE else 'is'
    return word


def say(words):
    """Words of an answer the way they are shown to the learner."""
    text = ' '.join('I' if word == 'i' else full(word) for word in words)
    return re.sub(r'\b(neighb|fav|col|lab)or', r'\1our', text)


def near(words, at):
    """The word at this place, or an empty one outside the sentence."""
    return words[at] if 0 <= at < len(words) else ''


def grammar(own, due):
    """Whether the two words differ in form only."""
    return (own in AUX and due in AUX or own in ARTICLE and due in ARTICLE or own in PREP and due in PREP
            or any(own in group and due in group for group in PRONOUN)
            or frozenset((own, due)) in MIXED | NUMBER | NEGATIVE or bool(bases(own) & bases(due)))


def compare(own, due):
    """The cheapest way from one sentence to the other, as the pairs of places that match and the changes."""
    small = AUX | ARTICLE | PREP | {'not'}
    swap = lambda a, b: 0 if equivalent(a, b) else 2.5 if not grammar(a, b) else 0.9 if bases(a) & bases(b) else 1
    single = lambda word: 1.1 if word in small else 1.6
    n, m = len(own), len(due)
    cost = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n, -1, -1):
        for j in range(m, -1, -1):
            ways = []
            if i < n and j < m:
                ways.append(swap(own[i], due[j]) + cost[i+1][j+1])
            if i < n:
                ways.append(single(own[i]) + cost[i+1][j])
            if j < m:
                ways.append(single(due[j]) + cost[i][j+1])
            cost[i][j] = min(ways, default=0)
    pairs, changes = [], []
    i = j = 0
    while i < n or j < m:
        if i < n and j < m and cost[i][j] == swap(own[i], due[j]) + cost[i+1][j+1]:
            pairs.append((i, j))
            if not equivalent(own[i], due[j]):
                changes.append(Change(own[i], due[j], i, j))
            i += 1
            j += 1
        elif i < n and cost[i][j] == single(own[i]) + cost[i+1][j]:
            changes.append(Change(own[i], '', i, j))
            i += 1
        else:
            changes.append(Change('', due[j], i, j))
            j += 1
    return cost[0][0], pairs, changes


def chained(steps):
    """What the auxiliaries say about the verb, or nothing when they do not go together."""
    perfect = going = passive = False
    for one, two in zip(steps, steps[1:]):
        two = {'be': 'base', 'have': 'base', 'been': 'done', 'being': 'ing'}.get(two, two)
        if one in MODAL | DO | {'to'} or one == '#d' and two == 'base':
            good = two == 'base'
        elif one in HAVE | {'#d'} or one == '#s' and two == 'done' and len(steps) > 2:
            good = perfect = two == 'done'
        elif one in BE | {'#s'}:
            good = two in ('ing', 'done')
            going |= two == 'ing' and one != 'being'
            passive |= two == 'done'
        else:
            good = False
        if not good:
            return None
    first = steps[0]
    if first in ('will', 'shall'):
        time = 'future'
    elif first in MODAL or first == '#d' and not perfect:
        time = 'modal'
    elif first in ('did', 'was', 'were', 'had', 'past', '#d'):
        time = 'past'
    elif first in ('to', 'ing', 'done'):
        time = first
    else:
        time = 'base' if first in ('be', 'been', 'being') else 'present'
    number = 's' if first in ('does', 'has', 'is', '#s', 'was', 's') else 'i' if first == 'am' else ''
    return time, perfect, going, passive, number


def verb(words, k, head):
    """Where the verb with this last word begins, and what it may mean. No meaning is left when its parts do not go together."""
    chain, start, at, asks = [], k, k - 1, False
    while at >= 0:
        word, before = words[at], near(words, at - 1)
        open_ = not chain or chain[0] in REST
        if word == 'to':
            if chain:
                break
            chain, start = [word], at
            helper = at - 1
            while helper > 0 and words[helper] in SUBJECT | {'not'}:
                helper -= 1
            if near(words, helper) in MODAL | DO:
                # Must to go, could you to help.
                chain, start = [words[helper], word], helper
            break
        # Did she call, do buses run, is Anna sleeping.
        if before in AUX and open_ and (word in SUBJECT or word not in AUX | ADVERB and (before in DO or at == 1)
                                        and not word.endswith('ly')):
            asks = True
        # Does your brother know.
        elif before in PLACE and near(words, at - 2) in AUX and not chain and word not in AUX | ADVERB | SUBJECT:
            asks = True
            at -= 1
        elif word in AUX and (open_ or chain[0] == 'to'):
            chain.insert(0, word)
            start = at
        elif word not in ADVERB and not word.endswith('ly'):
            break
        at -= 1
    forms = {form for base, form in readings(words[k]) if base == head and form not in ('', 'wrong')}
    if not chain:
        if 'past' in forms:
            forms.discard('done')
        # They not have lunch, she reading.
        if near(words, k-1) == 'not' and 'ing' not in forms or 'ing' in forms and near(words, k-1) in ('i', 'he', 'she', 'we', 'they'):
            forms = set()
    found = [chained([*chain, form]) for form in sorted(forms)]
    return start, [Verb(start, asks, *meaning) for meaning in found if meaning]


def told(words):
    """After `he said` the tense may stay or move back."""
    return any(bases(word) & REPORT for word in words)


def another_tense(own, head, a, b, tested):
    """Whether two good verb forms may both suit the sentence. Without a clear sign the learner decides."""
    before, words = own[max(0, a.start-5):a.start], set(own)
    times = {a.time, b.time}
    if not a.start and a.time == 'present' and b.asks:
        # Show me, could you show me.
        return True
    if a.passive != b.passive:
        return head in BOTH_WAYS
    if a.asks != b.asks:
        return False
    if a.time != b.time and times & NO_TIME:
        # He likes cooking, he likes to cook. After other verbs only one of the two is right.
        either = EITHER if tested else EITHER | CHANGED
        return (bool(times & {'modal', 'future'}) or any('help' in bases(word) for word in before)
                or times == {'to', 'ing'} and bool(bases(near(own, a.start-1)) & either))
    if a[2:6] == b[2:6]:
        return (a.number == b.number or bool(words & {'none', 'neither'}) or near(own, a.start-1) in ('data', 'family', 'team')
                or a.time == 'past' and bool(words & {'if', 'wish'}))
    if a.time in ('future', 'modal') and a.time != b.time and TIME & set(before) and not told(before):
        return False
    if a.time == b.time == 'present' and not a.perfect:
        if b.perfect:
            # She works here since May.
            lasts = 'since' in words or 'for' in words and any(map(SPAN.fullmatch, words))
            return not tested and not lasts
        return not tested or head not in STILL and not words & (HABIT if a.going else NOW)
    if a.time == b.time:
        # She has worked here for years, she has been working here for years.
        same = b.perfect if a.perfect else a.time == 'past' and (a.going or 'while' in words) or a.time == 'future' and not b.perfect
        return not tested or same or a.perfect and a.time != 'future'
    if times == {'present', 'past'}:
        now, then = (a, b) if a.time == 'present' else (b, a)
        if not now.perfect or then.perfect:
            return bool(words & {'as', 'though', 'case'}) or told(own[:a.start])
        if a is now:
            return not words & {'yesterday', 'ago', 'last'}
        return not tested or bool(words & {'already', 'just', 'yet', 'never'})
    if times == {'present', 'future'}:
        return a.time == 'future' or a.going or not tested
    if times == {'future', 'modal'}:
        return not (tested and told(own[:a.start]))
    return times != {'past', 'future'}


def settled(words):
    """Contractions as the words they stand for, and `why didn't you go` as `why did you not go`."""
    words = list(words)
    for i, word in enumerate(words):
        if word in SHORT:
            after = next((w for w in words[i+1:] if w not in ADVERB), '')
            forms = {form for _, form in readings(after)}
            if word == '#d':
                words[i] = 'had' if after == 'better' or 'done' in forms and 'base' not in {
                    form for head, form in readings(after) if head in VERBS} else 'would'
            elif 'ing' in forms or 'done' not in forms:
                words[i] = 'is'
            elif after in ('been', 'had', 'got'):
                words[i] = 'has'
        if word in AUX and words[i+1:i+2] == ['not'] and words[i+2:i+3] and words[i+2] in SUBJECT:
            words[i+1:i+3] = words[i+2], 'not'
    return words


def wrong_order(own, due, focus):
    """One group of words stands on the wrong side of another."""
    if own == due or sorted(own) != sorted(due):
        return False
    a = z = 0
    while own[a] == due[a]:
        a += 1
    while own[-1-z] == due[-1-z]:
        z += 1
    x, y = own[a:len(own)-z], due[a:len(due)-z]
    cut = next((n for n in range(1, len(x)) if x[n:] + x[:n] == y), 0)
    if not cut:
        return False
    for block, other in ((x[:cut], x[cut:]), (x[cut:], x[:cut])):
        if len(block) > 1:
            continue
        word = block[0]
        if word == 'not' and len(other) == 1 and other[0] in AUX:
            return True
        if word in PARTICLE and other[0] not in AUX:
            # Both `turn on the light` and `turn the light on` are good, but not `turn on it`.
            return len(other) == 1 and other[0] in OBJECT
        if word in AUX and other[0] not in ADVERB:
            return True
        if word in FREQUENCY and len(other) == 1 and other[0] in BE or word == 'enough' and len(other) == 1:
            return True
        if word in ADVERB | {'please'}:
            return False
    return set(x) <= focus and not any(word.isdigit() for word in x)


def bare(words):
    """Whether the thing named at this place may do without an article."""
    name = []
    for word in words[:4]:
        if word in AUX | PREP | ARTICLE | {'and', 'but', 'or', 'not'}:
            break
        name.append(word)
    return not name or bool(set(name) & BARE) or name[-1].endswith(('s', 'th')) or any(word.isdigit() for word in name)


def swapped(change, own, due, focus):
    """Why this word is wrong in the place of the expected one. Nothing when it may belong to another good translation."""
    i, j = change.i, change.j
    a, b = full(change.own, change.due), full(change.due, change.own)
    pair, tested, after = frozenset((a, b)), change.due in focus, near(due, j + 1)
    if a in ('in', 'on', 'at') and (after in FIXED.get(b, ()) or b == 'in' and after == 'the' and near(due, j + 2) in PARTS):
        return f'Проверь предлог. Вместо {a} здесь нужен {b}.'
    if pair in FREE or pair == {'this', 'these'} and after == 'data':
        return ''
    if pair == {'a', 'an'}:
        return 'Проверь первый звук после артикля. Перед гласным звуком нужен an, перед согласным a.'
    if pair <= ARTICLE:
        return f'Проверь артикль. Вместо {a} здесь нужен {b}.' if tested else ''
    if pair in NEGATIVE and 'not' in own[:i]:
        return f'Отрицание уже есть в not. Вместо {a} здесь нужно {b}.'
    if pair in MIXED | NUMBER and near(own, i + 1) != 'to':
        return f'Сравни {a} и {b}. Здесь подходит {b}.' if tested or pair in NUMBER else ''
    if pair <= PREP:
        return f'Проверь предлог. Вместо {a} здесь нужен {b}.' if tested else ''
    if pair == {'must', 'can'} and tested and a == 'must' and near(own, i + 1) == 'not':
        return 'Mustn’t говорит о запрете. Уверенность, что этого не может быть, передаёт can’t.'
    if pair <= MODAL:
        moved_back = pair in ({'will', 'would'}, {'can', 'could'}) and told(own[:i])
        return f'Сравни {a} и {b}. Здесь подходит {b}.' if tested and moved_back else ''
    # If he was here and if he were here, he said he is busy and he said he was busy, taller than me, do you mind my asking.
    if (pair == {'was', 'were'} and set(own) & {'if', 'wish', 'though'}
            or pair in ({'is', 'was'}, {'am', 'was'}, {'are', 'were'}) and told(own[:i])
            or pair & OBJECT and near(own, i - 1) in ('than', 'as') or pair & PLACE and after.endswith('ing')
            or 'i' in pair and 'too' in own):
        return ''
    if any(pair <= group for group in [BE, DO, HAVE, *PRONOUN]):
        return f'Сравни формы {say([a])} и {say([b])}. Проверь, кто участвует в действии и когда оно происходит.'
    if pair <= AUX:
        return '' if pair & MODAL or 'got' in {*own, *due} else f'Вместо {a} здесь нужно {b}.'
    if pair & LOOSE or not bases(a) & bases(b):
        return ''
    return f'Проверь форму. Вместо {say([a])} здесь нужно {say([b])}.'


def odd(word, words, at, tested, lost):
    """Why the sentence can't do without this word, or why it has no place there."""
    after, rest = near(words, at + 1), words[at+1:]
    if word == 'not':
        return 'Проверь отрицание. В ответе пропало «не».' if lost else 'В ответе появилось отрицание, и смысл изменился.'
    if word in ARTICLE:
        if lost:
            return f'Проверь артикль перед существительным. Здесь нужен {word}.' if tested or not bare(rest) else ''
        return f'Проверь артикль. Здесь {word} не нужен.' if tested else ''
    if word == 'to':
        return 'Проверь фразу ещё раз. В ней не хватает to.' if lost else 'Проверь место, где стоит to. Здесь эта часть не нужна.'
    if word in PREP:
        # We met Sunday, he slept two hours, all the seats, he came in. These are good with the preposition and without it.
        if (after in PREP | {'', 'home', 'this', 'that', 'next', 'last', 'every'}
                or word == 'on' and set(rest[:3]) & (DAYS | MONTHS | {'day', 'of'} | FIXED['on'])
                or word == 'for' and any(map(SPAN.fullmatch, rest[:4])) or word == 'of' and near(words, at - 1) in WHOLE):
            return ''
        return f'Проверь предлог. Здесь не хватает {word}.' if lost else f'Проверь предлог. Здесь {word} не нужен.'
    if word in MODAL | {'#d'} or word == 'be' and not at:
        return ''
    if word in AUX:
        return f'Проверь глагол. Здесь не хватает {full(word)}.' if lost else f'Проверь глагол. Здесь {full(word)} не нужно.'
    if word in ('it', 'there') and after in AUX:
        return (f'В английском предложении нужно подлежащее. Здесь не хватает {word}.' if lost else
                f'Подлежащее уже есть, поэтому {word} здесь не нужно.')
    return ''


FUTURE = re.compile(r'\b(if|unless|as soon as|when|until|before|after|whatever|wherever|whenever|whoever) '
                    r'(?:(?:i|you|he|she|it|we|they)|(?:the|my|your|his|her|our|their) \w+) (will|would)\b')
# These sequences are never right. The answer is also compared with the accepted ones, just in case.
BROKEN = [(re.compile(pattern), text) for pattern, text in (
    (r'(?:^|\b(?:what|where|when|why|how|who) )(?:do|does|did) (?:not )?(?:i|you|he|she|we|they) (?:not )?(must|can|could|should|will|would|may|might|am|is|are|was|were)\b',
     'После do, does и did стоит обычный глагол. Рядом с {0} они не нужны.'),
    (r'\bsaid (me|him|her|us|them)\b', 'После said нельзя сразу назвать собеседника. Скажи told {0}.'),
    (r'\bexplain(?:s|ed)? (me|him|us|them)\b', 'После explain перед собеседником нужен to, получается to {0}.'),
    (r'\bwant(?:s|ed)? that (?:i|you|he|she|we|they)\b', 'После want не нужно that. Сразу назови человека, а дальше скажи to с глаголом.'),
    (r'\bdespite (?:of|i|he|she|we|they)\b', 'После despite сразу идёт предмет или форма на ing. Перед целым предложением нужно although.'),
)]


def broken(own, targets):
    """A mistake that shows without a comparison word by word."""
    mine, good = ' '.join(own), [' '.join(due) for due in targets]
    for pattern, text in BROKEN:
        found = pattern.search(mine)
        if found and not any(pattern.search(due) for due in good):
            return text.format(*found.groups())
    found = FUTURE.search(mine)
    if found and any(re.search(rf'\b{found[1]}\b', due) for due in good) and not any(FUTURE.search(due) for due in good):
        return f'После {found[1]} в этой части предложения {found[2]} не нужно. Проверь время глагола.'


def alike(own, due):
    """Whether the words right before the verb are the same."""
    own, due = ([w for w in words if w not in ADVERB][-2:] for words in (own, due))
    return len(own) == len(due) and all(equivalent(a, b) or bases(a) & bases(b) for a, b in zip(own, due))


def forbidden(own, due):
    """Must not and do not have to are about different things."""
    mine, model = ' '.join(own), ' '.join(due)
    free = re.compile(r'\bnot (?:have|need) to\b|\bneed not\b')
    if 'must not' in mine and free.search(model) and 'must not' not in model:
        return 'Mustn’t говорит о запрете. Здесь речь о том, что делать это не обязательно.'
    if free.search(mine) and 'must not' in model and not free.search(model):
        return 'Здесь речь о запрете. Don’t have to говорит только о том, что делать это не обязательно.'


def verb_faults(own, due, shown, focus, pairs, left):
    """Compare every verb as a whole. Returns the mistakes, the changes outside verbs and whether some verb is unclear."""
    same = {(i, j) for i, j in pairs if equivalent(own[i], due[j])} | {(-1, -1), (len(own), len(due))}
    faults, unclear = [], False
    for i, j in pairs:
        a, b = own[i], due[j]
        for head in sorted(bases(a) & bases(b)):
            if head not in REGULAR and head not in VERBS or {a, b} & NEVER_VERB:
                continue
            start, mine = verb(own, i, head)
            first, model = verb(due, j, head)
            chain, target = own[start:i], due[first:j]
            inside = [c for c in left if 'not' not in (c.own, c.due) and (start <= c.i <= i if c.own else first <= c.j <= j)]
            if not model or not inside:
                continue
            # I am at work and I am working, a teacher and teaching, he not only fixed it and not only did he fix it.
            if (any(not helpers and near(words, at - 1) in PREP - {'to', 'about'}
                    or {form for base, form in readings(words[at]) if base == head} == {''}
                    for words, helpers, at in ((own, chain, i), (due, target, j)))
                    or due[0] in FRONT and own[0] != due[0] and any(v.asks for v in model)):
                unclear = True
                break
            if (head in STATE and any(word == head and BE & set(helpers) for word, helpers in ((a, chain), (b, target)))
                    or any(not helpers and bases(near(words, at - 1)) & LINK
                           for words, helpers, at in ((own, chain, i), (due, target, j)))):
                continue
            left = [c for c in left if c not in inside]
            timeless = {v.time for v in mine + model} & NO_TIME
            tested = all(word in focus or word in SUBJECT | ADVERB | SHORT for word in due[first:j+1])
            # We made him leave, we forced him to leave.
            if (mine and timeless and not alike(own[:start], due[:first])
                    or any(another_tense(own, head, x, y, tested) for x in mine for y in model)):
                unclear = True
                break
            sure = (bool(timeless & {'to', 'ing'}) or (start-1, first-1) in same and (i+1, j+1) in same if mine else
                    not chain or chain[-1:] == target[-1:] or chain[-1] in MODAL | DO | {'to'} or bool(timeless & {'to', 'ing'}))
            faults.append(Fault(i, f'Проверь форму. Вместо {say(shown[start:i+1])} здесь нужно {say(due[first:j+1])}.', sure))
            break
    return faults, left, unclear


def explain(own, due, shown, focus):
    """The reasons why the answer is wrong, or nothing when the rest of it may be another good translation."""
    _, pairs, left = compare(own, due)
    same = {(i, j) for i, j in pairs if equivalent(own[i], due[j])} | {(-1, -1), (len(own), len(due))}
    faults = []
    for i, j in pairs:
        # More cheap, more cheaper.
        extra = next((c for c in left if c.i == i-1 and c.own in ('more', 'most') and not c.due), None)
        if extra and due[j].endswith(('er', 'est')) and bases(own[i]) & bases(due[j]):
            left = [c for c in left if c.i != i and c is not extra]
            faults.append(Fault(i, f'Проверь сравнение. Вместо {extra.own} {shown[i]} здесь нужно {due[j]}.', True))
    found, left, unclear = verb_faults(own, due, shown, focus, pairs, left)
    faults += found
    extra, lost = ({full(getattr(c, side)) for c in left if not getattr(c, other)} for side, other in (('own', 'due'), ('due', 'own')))
    # A word that moved, and the short `but good` or `I would like some tea` without `it was` and `to have`.
    free = extra & lost
    for some in (extra, lost):
        if some & {'it', 'there', 'to'} and some & (BE | {'have'}):
            free |= some & (BE | {'it', 'there', 'to', 'have'})
    for c in left:
        if full(c.own or c.due) in free:
            text = ''
        elif c.own and c.due:
            text = swapped(c, own, due, focus)
        elif c.due:
            text = odd(c.due, due, c.j, c.due in focus, True)
        else:
            text = odd(c.own, own, c.i, bool({near(due, c.j - 1), near(due, c.j)} & focus), False)
        # A noun in place of a verb changes the article too, who cleans and who does the cleaning.
        if not text or not c.own and c.due in ARTICLE | PREP and (c.i, c.j + 1) not in same:
            unclear = True
        if text:
            around = (c.i - 1, c.j - 1) in same and (c.i + bool(c.own), c.j + bool(c.due)) in same
            # My brother and my brother's may both be good, depending on the words around.
            certain = c.due in BE if not c.own else bool(c.due) and not {c.own, c.due} & (DO | HAVE | MODAL | SHORT) and "'" not in c.own + c.due
            faults.append(Fault(c.i, text, around and certain))
    return [fault.text for fault in sorted(faults) if fault.sure or not unclear]


def find(own, targets, shown, focus=()):
    """The place of the nearest accepted translation and the reasons why the answer is wrong, if they are certain."""
    focus = set(focus)
    own, shown, targets = settled(own), settled(shown), [settled(due) for due in targets]
    if own in targets:
        return targets.index(own), []
    for n, due in enumerate(targets):
        if wrong_order(own, due, focus):
            return n, ['Слова подходят, но порядок другой. Сравни его с примером.']
    n = min(range(len(targets)), key=lambda n: compare(own, targets[n])[0])
    text = forbidden(own, targets[n]) or broken(own, targets)
    return n, [text] if text else list(dict.fromkeys(explain(own, targets[n], shown, focus)))
