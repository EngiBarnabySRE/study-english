"""Forms of an English headword: asked and asking for ask, took for take, happier for happy."""
import re

_DOUBLE = re.compile(r"[^aeiou]*[aeiou][bdfglmnprt]")
IRREGULAR = {k: v.split() for k, v in (line.split(":") for line in """
arise:arose arisen|awake:awoke awoken|be:am is are was were been|bear:bore borne|beat:beaten|become:became
begin:began begun|bend:bent|bind:bound|bite:bit bitten|bleed:bled|blow:blew blown|break:broke broken|breed:bred
bring:brought|build:built|burn:burnt|buy:bought|catch:caught|choose:chose chosen|cling:clung|come:came|creep:crept
deal:dealt|dig:dug|do:does did done|draw:drew drawn|dream:dreamt|drink:drank drunk|drive:drove driven|eat:ate eaten
fall:fell fallen|feed:fed|feel:felt|fight:fought|find:found|flee:fled|fling:flung|fly:flew flown|forbid:forbade forbidden
forget:forgot forgotten|forgive:forgave forgiven|freeze:froze frozen|get:got gotten|give:gave given|go:goes went gone
grind:ground|grow:grew grown|hang:hung|have:has had|hear:heard|hide:hid hidden|hold:held|keep:kept|kneel:knelt
know:knew known|lay:laid|lead:led|lean:leant|leap:leapt|learn:learnt|leave:left|lend:lent|lie:lay lain|light:lit
lose:lost|make:made|mean:meant|meet:met|mistake:mistook mistaken|overcome:overcame|overhear:overheard|oversleep:overslept
pay:paid|prove:proven|rebuild:rebuilt|repay:repaid|rewrite:rewrote rewritten|ride:rode ridden|ring:rang rung
rise:rose risen|run:ran|say:said|see:saw seen|seek:sought|sell:sold|send:sent|sew:sewn|shake:shook shaken|shine:shone
shoot:shot|show:shown|shrink:shrank shrunk|sing:sang sung|sink:sank sunk|sit:sat|sleep:slept|slide:slid|smell:smelt
sow:sown|speak:spoke spoken|spell:spelt|spend:spent|spill:spilt|spin:spun|spoil:spoilt|stand:stood|steal:stole stolen
stick:stuck|sting:stung|stink:stank stunk|stride:strode|strike:struck stricken|string:strung|swear:swore sworn
sweep:swept|swell:swollen|swim:swam swum|swing:swung|take:took taken|teach:taught|tear:tore torn|tell:told
think:thought|throw:threw thrown|undergo:underwent undergone|understand:understood|undo:undid undone|wake:woke woken
wear:wore worn|weave:wove woven|weep:wept|win:won|wind:wound|withdraw:withdrew withdrawn|withstand:withstood
wring:wrung|write:wrote written|panic:panicked panicking
child:children|foot:feet|goose:geese|knife:knives|leaf:leaves|life:lives|loaf:loaves|half:halves|man:men|mouse:mice
penny:pence|person:people|scarf:scarves|self:selves|shelf:shelves|thief:thieves|tooth:teeth|wife:wives|wolf:wolves
woman:women|crisis:crises|echo:echoes|hero:heroes|potato:potatoes|tomato:tomatoes|volcano:volcanoes
bad:worse worst|far:further furthest farther farthest|good:better best
""".strip().replace("\n", "|").split("|"))}
# Only these take -er and -est here: corn has no corner and numb has no number.
_COMPARED = frozenset("""
angry big bold brave brief bright broad busy calm cheap clean clear clever close cloudy cold cool crazy damp dark deep dirty
dry early easy fair fast few fine flat fresh friendly full funny great happy hard healthy heavy high hot hungry kind large
late lazy light long loud low lucky mild narrow near neat new nice noisy old pale plain poor pretty proud quick quiet rare
rich rough sad safe scary shallow sharp short silly simple slim slow small smart smooth soft sour steep strange strict
strong sunny sweet tall thick thin tidy tight tiny tough ugly warm weak wet wide wild windy wise young
""".split())
_STRESSED = frozenset("""admit begin commit compel control equip forget occur patrol permit prefer refer regret submit
transfer upset""".split())
_BRITISH = frozenset("cancel label marvel model quarrel signal travel tunnel".split())
_SAME = frozenset("news series species clothes".split())
# burnt and burned are both right. Other irregular verbs have no -ed form: seed is not a form of see.
_BOTH = frozenset("""awake burn dream hang kneel lean leap learn light lie prove shine sew show smell sow spell spill
spoil swell weave echo""".split())


def forms(word):
    """Expand an actual headword instead of stripping arbitrary suffixes from the text.

    So letter never becomes let, and news never becomes new.
    """
    yield from IRREGULAR.get(word, ())
    end = word[:-1] if word.endswith("e") else word[:-1] + "i" if word.endswith("y") and word[-2] not in "aeiou" else word
    doubled = word + word[-1] if _DOUBLE.fullmatch(word) or word in _STRESSED else None
    if word in _COMPARED:
        yield (doubled or end) + "er"
        yield (doubled or end) + "est"
    if word == "new" or word in _SAME:
        return
    if word.endswith("y") and word[-2] not in "aeiou":
        yield word[:-1] + "ies"
        yield word[:-1] + "ied"
        yield word + "ing"
        return
    past = word not in IRREGULAR or word in _BOTH
    if word not in ("be", "do", "go", "have"):
        yield word + ("es" if word.endswith(("s", "x", "sh", "ch", "z")) else "s")
    if word.endswith("e"):
        if past:
            yield word + "d"
        yield word + "ing" if word == "be" else (word if word.endswith(("ee", "ye", "oe")) else word[:-2] + "y" if word.endswith("ie") else word[:-1]) + "ing"
        return
    for stem in (word + word[-1], word) if word in _BRITISH else (doubled or word,):
        if past:
            yield stem + "ed"
        yield stem + "ing"


_SHORTENED = frozenset("he here how it let one she that there what when where who".split())
_OF = {}
for _word, _forms in IRREGULAR.items():
    for _form in _forms:
        _OF.setdefault(_form, []).append(_word)


def bases(form):
    """Headwords this form may belong to: took is take, planned is plan and never plane."""
    found = list(_OF.get(form, ()))
    for end in ("'s", "s", "es", "d", "ed", "ing", "r", "er", "st", "est"):
        stem = form.removesuffix(end)
        if stem == form or len(stem) < 2:
            continue
        if end == "'s":
            found += [stem] if stem not in _SHORTENED else []
            continue
        for word in (stem, stem + "e", stem[:-1] + "y", stem[:-1] + "ie", stem[:-1]):
            if word not in found and len(word) > 1 and form in forms(word):
                found.append(word)
    return found
