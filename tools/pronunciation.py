"""Offline, broad American pronunciation for the English–Russian card builder.

Install cmudict==1.1.3 in the build environment. Reading the dictionary as data
keeps both the deck and the runtime independent of the cmudict package.
"""
from functools import lru_cache
from importlib.util import find_spec
from pathlib import Path


@lru_cache(maxsize=1)
def _dictionary() -> dict[str, str]:
    spec = find_spec("cmudict")
    if spec is None or not spec.submodule_search_locations:
        raise ModuleNotFoundError("Для сборки нужен cmudict==1.1.3")
    path = Path(spec.submodule_search_locations[0]) / "data" / "cmudict.dict"
    with path.open(encoding="utf-8") as source:
        return dict(line.partition("#")[0].strip().split(maxsplit=1)
                    for line in source if line.strip() and not line.startswith("#"))


# Resolve homographs by the meaning used on the cards. Read is the infinitive,
# invalid describes a ticket, and rebound is a basketball noun.
_BY_POS = {
    ("duplicate", "n"): "D UW1 P L IH0 K AH0 T",
    ("overthrow", "v"): "OW2 V ER0 TH R OW1",
    ("recess", "n"): "R IY1 S EH2 S",
    ("subordinate", "n"): "S AH0 B AO1 R D AH0 N AH0 T",
    ("oversee", "v"): "OW2 V ER0 S IY1",
    ("recognizable", "a"): "R EH1 K AH0 G N AY2 Z AH0 B AH0 L",
    ("heroine", "n"): "HH EH1 R OW0 IH0 N",
    ("proliferation", "n"): "P R AH0 L IH2 F ER0 EY1 SH AH0 N",
    ("approximate", "v"): "AH0 P R AA1 K S AH0 M EY2 T",
    ("associate", "v"): "AH0 S OW1 S IY0 EY2 T",
    ("compress", "v"): "K AH0 M P R EH1 S",
    ("defect", "v"): "D IH0 F EH1 K T",
    ("digest", "n"): "D AY1 JH EH0 S T",
    ("intrigue", "n"): "IH1 N T R IY0 G",
    ("invalid", "a"): "IH0 N V AE1 L IH0 D",
    ("minute", "n"): "M IH1 N IH0 T",
    ("minute", "a"): "M AY0 N UW1 T",
    ("perfume", "n"): "P ER1 F Y UW2 M",
    ("project", "v"): "P R AH0 JH EH1 K T",
    ("read", "v"): "R IY1 D",
    ("rebound", "n"): "R IY1 B AW2 N D",
    ("research", "n"): "R IY1 S ER2 CH",
    ("transplant", "n"): "T R AE1 N S P L AE2 N T",
    ("underestimate", "v"): "AH2 N D ER0 EH1 S T AH0 M EY2 T",
    ("underestimate", "n"): "AH2 N D ER0 EH1 S T AH0 M AH0 T",
    ("use", "v"): "Y UW1 Z",
}

# Additional headwords, stress corrections, and careful citation forms.
_SPECIAL = {
    "indoors": "IH2 N D AO1 R Z",
    "nineteen": "N AY2 N T IY1 N",
    "remembrance": "R IH0 M EH1 M B R AH0 N S",
    "luxurious": "L AH2 G ZH UH1 R IY0 AH0 S",
    "comprehension": "K AA2 M P R AH0 HH EH1 N SH AH0 N",
    "librarian": "L AY0 B R EH1 R IY0 AH0 N",
    "satisfactory": "S AE2 T IH0 S F AE1 K T ER0 IY0",
    "columnist": "K AA1 L AH0 M N IH0 S T",
    "lettuce": "L EH1 T IH0 S",
    "according to": "AH0 K AO1 R D IH0 NG T AH0",
    "footballer": "F UH1 T B AO2 L ER0",
    "councillor": "K AW1 N S AH0 L ER0",
    "actually": "AE1 K CH UW0 AH0 L IY0",
    "basil": "B EY1 Z AH0 L",
    "basket": "B AE1 S K IH0 T",
    "believer": "B IH0 L IY1 V ER0",
    "bracelet": "B R EY1 S L IH0 T",
    "bulletin": "B UH1 L AH0 T IH0 N",
    "capsule": "K AE1 P S UW2 L",
    "ceramic": "S AH0 R AE1 M IH0 K",
    "comet": "K AA1 M IH0 T",
    "courier": "K UH1 R IY0 ER0",
    "crooked": "K R UH1 K IH0 D",
    "definite": "D EH1 F AH0 N IH0 T",
    "diploma": "D IH0 P L OW1 M AH0",
    "diplomacy": "D IH0 P L OW1 M AH0 S IY0",
    "endurance": "IH0 N D UH1 R AH0 N S",
    "evacuate": "IH0 V AE1 K Y UW0 EY2 T",
    "evacuation": "IH0 V AE2 K Y UW0 EY1 SH AH0 N",
    "handmade": "HH AE2 N D M EY1 D",
    "here": "HH IH1 R",
    "horrific": "HH AH0 R IH1 F IH0 K",
    "inject": "IH0 N JH EH1 K T",
    "indirectly": "IH2 N D IH0 R EH1 K T L IY0",
    "insecure": "IH2 N S IH0 K Y UH1 R",
    "magnet": "M AE1 G N IH0 T",
    "miniature": "M IH1 N IY0 AH0 CH ER0",
    "mythology": "M IH0 TH AA1 L AH0 JH IY0",
    "palette": "P AE1 L IH0 T",
    "penguin": "P EH1 NG G W IH0 N",
    "precision": "P R IH0 S IH1 ZH AH0 N",
    "prediction": "P R IH0 D IH1 K SH AH0 N",
    "presenter": "P R IH0 Z EH1 N T ER0",
    "probably": "P R AA1 B AH0 B L IY0",
    "psychiatrist": "S AY0 K AY1 AH0 T R IH0 S T",
    "psychologist": "S AY0 K AA1 L AH0 JH IH0 S T",
    "query": "K W IH1 R IY0",
    "receptor": "R IH0 S EH1 P T ER0",
    "remotely": "R IH0 M OW1 T L IY0",
    "restricted": "R IH0 S T R IH1 K T IH0 D",
    "reunite": "R IY2 Y UW0 N AY1 T",
    "specimen": "S P EH1 S AH0 M IH0 N",
    "subdivision": "S AH2 B D IH0 V IH1 ZH AH0 N",
    "undermine": "AH2 N D ER0 M AY1 N",
    "unreasonable": "AH2 N R IY1 Z AH0 N AH0 B AH0 L",
    "velvet": "V EH1 L V IH0 T",
    "wicket": "W IH1 K IH0 T",
}

# Prefer the clearly articulated American alternative in cmudict 1.1.3.
_SECOND = frozenset("""
    absorption agricultural apparel apprentice article baggage barracks business
    caravan carrot catalyst chalk challenger community creditor cruelty cyclist
    descended designation dictator digit drainage employer enlarge expenditure
    fertility financial fisherman harness incidence injected insanity iris language
    luggage magistrate management manifesto medical mentality mileage military
    minister nationality negligence numerical peculiar practice primitive puppet
    purity recording recycling rigid salvage sausage several simplicity skeptical
    statistically stereotype syrup themselves theoretically upright uprising
    validity vanity woodland yours
""".split())

# A few compounds have two primary marks in CMU. Others keep the first.
_STRESS_LAST = frozenset("""
    outdoors nineteenth downstairs worthwhile realization downstream downhill goodwill
""".split())


def _phones(word: str, pos: str) -> list[str]:
    source = _BY_POS.get((word, pos)) or _SPECIAL.get(word)
    if source is None:
        key = word + "(2)" if word in _SECOND else word
        if word in {"director", "directive"}:
            key = word + "(4)"
        source = _dictionary().get(key)
    if not source:
        raise ValueError(f"Нет произношения для {word!r}")
    phones = source.split()
    main = [i for i, p in enumerate(phones) if p.endswith("1")]
    if not main:
        raise ValueError(f"Нет основного ударения для {word!r}")
    primary = main[-1] if word in _STRESS_LAST else main[0]
    for i in main:
        if i != primary:
            phones[i] = phones[i][:-1] + "2"
    if word.startswith("un") and phones[:2] == ["AH0", "N"]:
        phones[0] = "AH2"
    # In career, original, etc., /r/ begins the next syllable. Respect
    # compound boundaries (under-estimate, inter-active).
    if not word.startswith(("under", "inter")):
        for i in reversed(range(len(phones) - 1)):
            if phones[i] == "ER0" and phones[i + 1][-1].isdigit():
                phones[i:i + 1] = ["AH0", "R"]
    return phones

# IPA, approximate Russian reading, familiar examples of the stressed vowel.
_VOWELS = {
    "AA": ("ɑː", "аа", "hot", "stop"),
    "AE": ("æ", "э", "cat", "bag"),
    "AH": ("ʌ", "а", "cup", "sun"),
    "AO": ("ɔː", "оо", "ball", "law"),
    "AW": ("aʊ", "ау", "now", "house"),
    "AY": ("aɪ", "ай", "my", "time"),
    "EH": ("e", "э", "bed", "ten"),
    "ER": ("ɝː", "ёр", "bird", "first"),
    "EY": ("eɪ", "эй", "day", "name"),
    "IH": ("ɪ", "и", "sit", "big"),
    "IY": ("iː", "ии", "see", "green"),
    "OW": ("oʊ", "оу", "go", "home"),
    "OY": ("ɔɪ", "ой", "boy", "toy"),
    "UH": ("ʊ", "у", "book", "good"),
    "UW": ("uː", "уу", "blue", "food"),
}

_CONSONANTS = {
    "B": ("b", "б"), "CH": ("tʃ", "ч"), "D": ("d", "д"), "DH": ("ð", "з"),
    "F": ("f", "ф"), "G": ("ɡ", "г"), "HH": ("h", "х"), "JH": ("dʒ", "дж"),
    "K": ("k", "к"), "L": ("l", "л"), "M": ("m", "м"), "N": ("n", "н"),
    "NG": ("ŋ", "нг"), "P": ("p", "п"), "R": ("r", "р"), "S": ("s", "с"),
    "SH": ("ʃ", "ш"), "T": ("t", "т"), "TH": ("θ", "с"), "V": ("v", "в"),
    "W": ("w", "у"), "Y": ("j", "й"), "Z": ("z", "з"), "ZH": ("ʒ", "ж"),
}

# Longest legal onset, limited to clusters actually used in English.
_ONSETS = {
    "P R", "P L", "B R", "B L", "T R", "T W", "D R", "D W",
    "K R", "K L", "K W", "G R", "G L", "G W", "F R", "F L",
    "S L", "S M", "S N", "S P", "S T", "S K", "S W", "SH R", "TH R",
    "S P L", "S P R", "S T R", "S K R", "S K W", "S K L",
    "K Y", "P Y", "B Y", "F Y", "V Y", "M Y", "HH Y", "S K Y", "G Y",
}


def _onset(phones: list[str], previous: int, vowel: int) -> int:
    start = vowel
    for n in range(min(3, vowel - previous - 1), 0, -1):
        cluster = " ".join(phones[vowel - n:vowel])
        if cluster in _ONSETS or (n == 1 and cluster != "NG"):
            start = vowel - n
            break
    # Keep a stressed short vowel closed in the Russian syllable guide.
    if (start == previous + 1 and start < vowel and
            phones[previous] in {"AE1", "EH1", "IH1", "AH1", "UH1"} and
            phones[start] not in {"HH", "W", "Y"} and
            (vowel - start > 1 or phones[vowel] in {"AH0", "ER0"})):
        start += 1
    return start


def _sounds(phones: list[str], index: int) -> tuple[str, str]:
    phone = phones[index]
    if phone in _CONSONANTS:
        if phone == "W" and index + 1 < len(phones) and phones[index + 1].startswith(("UW", "UH")):
            return "w", "в"
        if phone == "NG" and phones[index + 1:index + 2] == ["G"]:
            return "ŋ", "н"
        return _CONSONANTS[phone]
    if phone == "AH0":
        return "ə", "э"
    if phone == "ER0":
        return "ɚ", "эр"
    if phone == "IY0" and (index == len(phones) - 1 or phones[index + 1][-1].isdigit()):
        return "i", "и"
    if phone == "UW0" and (index == len(phones) - 1 or phones[index + 1][-1].isdigit()):
        return "u", "у"
    ipa, ru, *_ = _VOWELS[phone[:-1]]
    if phone[:-1] in {"AA", "AO"} and (
            (index + 1 < len(phones) and phones[index + 1] == "R") or
            (index and phones[index - 1] == "W")):
        ru = ru[0]
    return ipa, ru


def _hint(word: str, phones: list[str], primary: int) -> str:
    sound, _, example, backup = _VOWELS[phones[primary][:-1]]
    if word == example:
        example = backup
    hint = f"{sound} как в {example}"
    for key, detail in (
        ("TH", "θ как в think, кончик языка между зубами, без голоса"),
        ("DH", "ð как в this, кончик языка между зубами, с голосом"),
        ("W", "w как в we, губы округлены"),
        ("NG", "ŋ как в sing, носовой звук"),
    ):
        if key in phones:
            if key == "DH" and word == "this":
                detail = detail.replace("this", "they")
            return f"{hint}, {detail}"
    return hint


def pronounce(word: str, pos: str) -> tuple[str, str, str]:
    """Return slash-delimited IPA, Russian syllables and a learner's cue."""
    word = word.strip().lower().replace("_", " ")
    phones = _phones(word, pos)
    vowels = [i for i, phone in enumerate(phones) if phone[-1].isdigit()]
    primary = next(i for i in vowels if phones[i].endswith("1"))
    starts = [0] + [_onset(phones, a, b) for a, b in zip(vowels, vowels[1:])]
    if word in {"sidewalk", "unarmed", "unexpectedly", "unavailable", "unofficial", "unauthorized"}:
        starts[1] = vowels[0] + 2
    if word.startswith("dis") and phones[:3] == ["D", "IH0", "S"]:
        starts[1] = 3
    # Keep at most one secondary stress, away from the primary stress.
    secondary = next((v for v in reversed(vowels[:max(0, vowels.index(primary) - 1)])
                      if phones[v].endswith("2")), None)
    ipa, ru = [], []
    for syllable, (start, vowel, end) in enumerate(zip(starts, vowels, starts[1:] + [len(phones)])):
        if word == "according to" and syllable == 3:
            ipa.append(" ")
            ru.append(" ")
        elif syllable:
            ru.append("-")
        if vowel == primary and len(vowels) > 1:
            ipa.append("ˈ")
        elif vowel == secondary:
            ipa.append("ˌ")
        sounds = [_sounds(phones, i) for i in range(start, end)]
        ipa.extend(i for i, _ in sounds)
        reading = "".join(r for _, r in sounds)
        reading = reading.replace("йу", "ю").replace("йа", "я").replace("йэ", "е")
        ru.append(reading.upper() if vowel == primary else reading)
    return "/" + "".join(ipa) + "/", "".join(ru), _hint(word, phones, primary)
