"""Text to Kokoro phonemes with misaki, plus what misaki gets wrong in our phrases.

Symbols are those of misaki: https://github.com/hexgrad/misaki/blob/main/EN_PHONES.md
"""
import re

from misaki import en

# Words that misaki does not know or reads differently from our cards. American only.
LEXICON = {
    "mortis": "mˈɔɹtɪs", "knick-knack": "nˈɪknˌæk", "knick-knacks": "nˈɪknˌæks", "cron": "kɹˈɑn",
    "shenanigan": "ʃənˈænəɡən", "shenanigans": "ʃənˈænəɡənz", "namespace": "nˈAmspˌAs", "blonde": "blˈɑnd",
    "hometown": "hˈOmtˌWn", "headphone": "hˈɛdfˌOn", "fest": "fˈɛst", "stdout": "stˈændəɹd ˈWt",
    "stderr": "stˈændəɹd ˈɛɹəɹ", "sed": "sˈɛd", "uniq": "junˈik", "nginx": "ˌɛnʤənˈɛks", "config": "kˈɑnfɪɡ",
    "frontend": "fɹˈʌntˌɛnd", "healthcheck": "hˈɛlθʧˌɛk", "kubernetes": "kˌubəɹnˈɛTiz",
    "observability": "əbzˌɜɹvəbˈɪləTi", "remedied": "ɹˈɛmədid", "treehouse": "tɹˈihˌWs", "seatbelts": "sˈitbˌɛlts",
    "donuts": "dˈOnˌʌts", "café": "kæfˈA", "denied": "dənˈId", "payphone": "pˈAfˌOn", "withdrew": "wɪðdɹˈu",
    "messi": "mˈɛsi", "gunmen": "ɡˈʌnmən", "touchscreen": "tˈʌʧskɹˌin", "heavier": "hˈɛviəɹ", "copied": "kˈɑpid",
    "nodded": "nˈɑdəd", "bookshop": "bˈʊkʃˌɑp", "schoolchildren": "skˈulʧˌɪldɹən", "beauchamp": "bˈiʧəm",
    "beethoven's": "bˈAtˌOvənz", "baikal": "bIkˈɑl", "kilimanjaro": "kˌɪləmənʤˈɑɹO", "bellwick": "bˈɛlwɪk",
    "redford": "ɹˈɛdfəɹd", "agnes": "ˈæɡnəs", "aya": "ˈIə", "carla": "kˈɑɹlə", "celia": "sˈiliə", "celia's": "sˈiliəz",
    "edwin": "ˈɛdwɪn", "eva": "ˈivə", "fran": "fɹˈæn", "gordon": "ɡˈɔɹdᵊn", "gordon's": "ɡˈɔɹdᵊnz", "ira": "ˈɪɹə",
    "jo": "ʤˈO", "jo's": "ʤˈOz", "kim": "kˈɪm", "lia": "lˈiə", "lina": "lˈinə", "lucia": "lˈuʃə", "lucia's": "lˈuʃəz",
    "mia": "mˈiə", "mina": "mˈinə", "nina": "nˈinə", "olga": "ˈOlɡə", "olya": "ˈOljə", "rafael": "ɹˌɑfIˈɛl",
    "rita": "ɹˈiTə",
    "anya": "ˈɑnjə", "liz": "lˈɪz", "paul's": "pˈɔlz", "priya": "pɹˈiə", "busier": "bˈɪziəɹ", "cafés": "kæfˈAz",
    "anxious": "ˈæŋkʃəs", "athletic": "æθlˈɛTɪk", "athletics": "æθlˈɛTɪks", "basil": "bˈAzᵊl",
    "consortium": "kənsˈɔɹʃiəm", "derby": "dˈɜɹbi", "disguise": "dɪsɡˈIz", "disguised": "dɪsɡˈIzd",
    "disgusting": "dɪsɡˈʌstɪŋ", "massage": "məsˈɑʒ", "niche": "nˈiʃ", "premiere": "pɹəmˈɪɹ", "prestige": "pɹɛstˈiʒ",
    "terminate": "tˈɜɹmənˌAt", "terminated": "tˈɜɹmənˌATᵻd",
    "paul": "pˈɔl", "emily": "ˈɛməli", "ms": "mˈɪz", "caruso": "kəɹˈusO", "sara": "sˈɛɹə", "coober": "kˈubəɹ",
    "pedy": "pˈidi", "hairdryer": "hˈɛɹdɹˌIəɹ", "boris": "bˈɔɹɪs", "cucina": "kuʧˈinə", "sono": "sˈOnO",
    "banca": "bˈɑŋkə", "stanca": "stˈɑŋkə", "owney": "ˈOni", "martino": "mɑɹtˈinO", "paula": "pˈɔlə", "annie": "ˈæni",
    "kopchovsky": "kɑpʧˈɔfski", "harvard": "hˈɑɹvəɹd", "ines": "ɪnˈɛs", "klein": "klˈIn", "osman": "ˈɑzmən",
    "ellie": "ˈɛli", "felix": "fˈilɪks", "linda": "lˈɪndə", "lindaaaa": "lˈɪndəː", "ingrid": "ˈɪŋɡɹɪd", "marta": "mˈɑɹTə",
    "eiffel": "ˈIfᵊl", "lustig": "lˈʌstɪɡ", "andré": "ˈɑndɹˌA", "poisson": "pwɑsˈɔn", "kevin": "kˈɛvən", "novak": "nˈOvæk",
    "irene": "Iɹˈin", "stephanie": "stˈɛfəni", "shirley": "ʃˈɜɹli", "postwoman": "pˈOstwˌʊmən", "berit": "bˈɛɹɪt",
    "aldous": "ˈɔldəs", "viktor": "vˈɪktəɹ", "emil": "əmˈil", "félix": "fˈAlɪks", "carvajal": "kˌɑɹvəhˈɑl",
    "taunyane": "tWnjˈɑni", "lorz": "lˈɔɹz", "stefan": "stˈɛfən", "arnold": "ˈɑɹnᵊld", "belville": "bˈɛlvɪl",
    "jessop": "ʤˈɛsəp", "ana": "ˈɑnə", "abara": "əbˈɑɹə", "whitlock": "wˈɪtlˌɑk", "susie": "sˈuzi", "gomera": "ɡOmˈɛɹə",
    "silbo": "sˈɪlbO", "osei": "OsˈA", "heyerdahl": "hˈAəɹdˌɑl", "pemberton": "pˈɛmbəɹtən", "noor": "nˈʊɹ",
    "lindqvist": "lˈɪndkvɪst", "millbrook": "mˈɪlbɹˌʊk", "oakley": "ˈOkli", "grandchildren": "ɡɹˈændʧˌɪldɹən",
    "vera": "vˈɛɹə", "ari": "ˈɑɹi", "jon": "ʤˈɑn", "ed": "ˈɛd", "elsa": "ˈɛlsə", "dina": "dˈinə", "neil": "nˈil",
    "marek": "mˈɑɹɛk", "lena": "lˈinə",
    "poo": "pˈu", "westray": "wˈɛstɹA", "olivia": "əlˈɪviə", "zoe": "zˈOi", "pavel": "pˈɑvᵊl", "kishi": "kˈiʃi",
    "tama": "tˈɑmə", "gustav": "ɡˈʊstɑv", "theo": "θˈiO", "ross": "ɹˈɔs", "kaldi": "kˈɑldi", "montagu": "mˈɑntəɡjˌu",
    "frigg": "fɹˈɪɡ", "theodore": "θˈiədˌɔɹ", "roosevelt": "ɹˈOzəvˌɛlt", "morris": "mˈɔɹɪs", "omar": "ˈOmɑɹ",
    "ann": "ˈæn", "lind": "lˈɪnd", "karl": "kˈɑɹl", "edith": "ˈidɪθ", "shh": "ʃː", "popov": "pˈOpɔf", "diaz": "dˈiɑz",
    "olav": "ˈOlɑv", "hong": "hˈɔŋ", "kong": "kˈɔŋ", "vic": "vˈɪk", "lou": "lˈu", "olsen": "ˈOlsən", "dunn": "dˈʌn",
    "clara": "klˈɛɹə", "rosie": "ɹˈOzi", "brian": "bɹˈIən", "aldo": "ˈɑldO", "sincerest": "sɪnsˈɪɹəst",
    "maurizio": "mWɹˈItsiO", "cattelan": "kˌɑTəlˈɑn", "shizo": "ʃˈizO", "kanakuri": "kˌɑnəkˈʊɹi", "wojtek": "vˈYtɛk",
    "cassino": "kəsˈinO", "momofuku": "mˌOməfˈuku", "ando": "ˈɑndO", "garcias": "ɡɑɹsˈiəz", "percy": "pˈɜɹsi",
    "balto": "bˈæltO", "mestral": "mɛstɹˈɑl", "de": "də", "lyon": "liˈɔn", "ravenmaster": "ɹˈAvənmˌæstəɹ", "fosbury": "fˈɑzbəɹi",
    "ivo": "ˈivO", "asha": "ˈɑʃə", "ott": "ˈɑt", "antoine": "ɑntwˈɑn", "napier": "nˈApiəɹ", "karim": "kəɹˈim",
    "diego": "diˈAɡO", "yuki": "jˈuki", "gina": "ʤˈinə", "zub": "zˈub", "blum": "blˈum", "misha": "mˈiʃə",
    "höger": "hˈʌɡəɹ", "gävle": "jˈɛvlə", "santa": "sˈæntə", "claus": "klˈɔz", "nanni": "nˈɑni",
    "ea-nasir": "ˌAənˈɑsɪɹ", "meredith": "mˈɛɹədɪθ", "bach": "bˈɑk", "druyan": "dɹuˈæn", "helga": "hˈɛlɡə",
    "raymond": "ɹˈAmənd", "jonas": "ʤˈOnəs", "okene": "OkˈAnA", "dabbawalas": "dˈɑbəwˌɑləz", "jules": "ʤˈulz",
    "verne": "vˈɜɹn", "bly": "blˈI", "bisland": "bˈɪzlənd", "boaty": "bˈOTi", "mcboatface": "mɪkbˈOtfˌAs",
    "attenborough": "ˈætᵊnbəɹə", "rio": "ɹˈiO", "oll": "ˈɔl", "korrect": "kəɹˈɛkt", "buren": "bjˈʊɹən",
    "kinderhook": "kˈɪndəɹhˌʊk", "allen": "ˈælən", "mei": "mˈA", "wifi": "wˈIfˌI", "sato": "sˈɑtO", "potts": "pˈɑts",
    "rossi": "ɹˈɔsi", "aronson": "ˈɛɹənsən", "greta": "ɡɹˈɛTə", "schubert": "ʃˈubəɹt", "mozart": "mˈOtsɑɹt",
    "elvis": "ˈɛlvɪs", "haas": "hˈɑs", "nadia": "nˈɑdiə", "carmen": "kˈɑɹmən", "regis": "ɹˈiʤɪs", "erasto": "əɹˈɑstO",
    "mpemba": "əmpˈɛmbə", "osborne": "ˈɑzbɔɹn", "stradivari": "stɹˌædəvˈɑɹi", "pando": "pˈændO",
    "shackleton": "ʃˈækᵊltən", "gerald": "ʤˈɛɹᵊld", "weiss": "vˈIs", "annaberg": "ˈænəbəɹɡ", "krause": "kɹˈWzə",
    "hitchhikers": "hˈɪʧhˌIkəɹz", "civilisation": "sˌɪvələzˈAʃən", "adeyemi": "ˌɑdAjˈAmi", "lotte": "lˈɔTə",
    "eddie": "ˈɛdi", "bruce": "bɹˈus", "alexey": "əlˈɛksA", "pajitnov": "pˈæʤɪtnɑf", "tetris": "tˈɛtɹɪs",
    "henk": "hˈɛŋk", "piotr": "pjˈɔtəɹ", "lasagne": "ləzˈɑnjə", "yusuf": "jˈusəf", "tomas": "təmˈɑs", "bruun": "bɹˈun",
    "farr": "fˈɑɹ", "paal": "pˈɔl", "irena": "IɹˈAnə",
    "ignaz": "ˈɪɡnɑts", "semmelweis": "zˈɛməlvˌIs", "midwives": "mˈɪdwˌIvz", "pasteur": "pæstˈɜɹ",
    "juliane": "ʤˌuliˈɑnə", "koepcke": "kˈɛpkə", "broccoli": "bɹˈɑkəli", "parnell": "pɑɹnˈɛl",
    "mainstone": "mˈAnstˌOn", "ig": "ˈɪɡ", "stanislav": "stˈænəslˌɑv", "petrov": "pˈɛtɹˌɔf", "margaret": "mˈɑɹɡɹət",
    "margarete": "mˌɑɹɡəɹˈATə", "hedwig": "hˈɛdwɪɡ", "bea": "bˈi", "alma": "ˈælmə", "eleanor": "ˈɛlənˌɔɹ",
    "abbott": "ˈæbət", "hallstead": "hˈælstˌɛd", "lukas": "lˈukəs", "mirela": "mɪɹˈɛlə", "lightest": "lˈITəst",
    "owusu": "Owˈusu", "lindt": "lˈɪnt", "tidied": "tˈIdid", "okafor": "Okˈɑfɔɹ", "dragan": "dɹˈɑɡən",
    "rosalind": "ɹˈɑzələnd", "halloran": "hˈæləɹən", "cowley": "kˈWli", "agatha": "ˈæɡəθə", "neele": "nˈil",
    "conan": "kˈOnən", "doyle": "dˈYl", "harrogate": "hˈɛɹəɡət", "tressa": "tɹˈɛsə", "groce": "ɡɹˈOs",
    "martha": "mˈɑɹθə", "chilmark": "ʧˈɪlmˌɑɹk", "katie": "kˈATi", "mcarthur": "məkˈɑɹθəɹ", "oddest": "ˈɑdəst",
    "kruger": "kɹˈuɡəɹ", "conrad": "kˈɑnɹˌæd", "gerry": "ʤˈɛɹi", "aux": "ˈɔks", "gaz": "ɡˈæz", "nige": "nˈIʤ",
    "tock": "tˈɑk", "tighter": "tˈITəɹ", "mortified": "mˈɔɹTəfˌId", "okoro": "OkˈɔɹO", "aurel": "ɔɹˈɛl",
    "niagara": "nIˈæɡɹə", "abdi": "ˈæbdi", "halloway": "hˈæləwˌA", "ursula": "ˈɜɹsələ", "fräulein": "fɹˈYlIn",
    "stolz": "stˈɔlts", "feld": "fˈɛld", "pym": "pˈɪm", "lunt": "lˈʌnt", "haldane": "hˈɔldAn", "ferris": "fˈɛɹɪs",
    "lorne": "lˈɔɹn", "matthias": "məθˈIəs", "selkirk": "sˈɛlkɜɹk", "defoe": "dəfˈO", "robinson": "ɹˈɑbənsən",
    "crusoe": "kɹˈusO", "hedy": "hˈɛdi", "lamarr": "ləmˈɑɹ", "antheil": "ˈæntIl", "kodak": "kˈOdˌæk",
    "sasson": "sˈæsən", "troffea": "tɹOfˈAə", "vitus": "vˈITəs", "dev": "dˈɛv", "luke": "lˈuk", "aegid": "ˈAɡɪd",
    "brandt": "bɹˈænt", "huber": "hjˈubəɹ", "skerra": "skˈɛɹə", "oduya": "Odˈujə", "petersen": "pˈiTəɹsən",
    "jana": "jˈɑnə", "blackcurrant": "blˈækkˌɜɹənt", "kroll": "kɹˈOl", "dieu": "djˈʌ", "ilse": "ˈɪlsə",
    "marlow": "mˈɑɹlO", "byron": "bˈIɹən", "polidori": "pˌɑlɪdˈɔɹi", "godwin": "ɡˈɑdwən", "semper": "sˈɛmpəɹ",
    "goldgar": "ɡˈOldɡˌɑɹ", "jose": "hOzˈA", "séances": "sˈAˌɑnsᵻz", "howe": "hˈW", "priddel": "pɹɪdˈɛl",
    "carlile": "kɑɹlˈIl", "daren't": "dˈɛɹənt", "voss": "vˈɔs", "beethoven": "bˈAtˌOvən", "skilfully": "skˈɪlfəli",
    "tully": "tˈʌli", "karlsson": "kˈɑɹlsən", "coastguard": "kˈOstɡˌɑɹd", "didcot": "dˈɪdkɑt", "ssh": "ʃː",
    "avery": "ˈAvəɹi", "biscay": "bˈɪskA", "lorenz": "lˈɔɹɛnz", "henrik": "hˈɛnɹɪk", "dunning-kruger": "dˈʌnɪŋ kɹˈuɡəɹ",
    "mira": "mˈɪɹə", "olena": "OlˈAnə", "beth": "bˈɛθ", "dino": "dˈinO", "jawed": "ʤˈɑwəd", "denis": "dˈɛnɪs",
    "parmentier": "pˌɑɹməntjˈA", "bernd": "bˈɛɹnt", "los": "lˈɔs", "angeles": "ˈænʤələs",
    "anselm": "ˈænsɛlm", "ikea": "ˌIkˈiə", "kraaa": "kɹˈɑː", "hollywoodland": "hˈɑliwˌʊdlˌænd",
    "ollywoodland": "ˈɑliwˌʊdlˌænd",
}
# A lone word has no sentence around it, so its card decides which pronunciation comes first.
HEADWORDS = {
    "torment": "tɔɹmˈɛnt", "deliberate": "dəlˈɪbəɹət", "content": "kəntˈɛnt", "wind": "wˈInd", "conduct": "kəndˈʌkt",
    "excuse": "ɪkskjˈus", "object": "ˈɑbʤəkt", "permit": "pəɹmˈɪt", "advocate": "ˈædvəkət", "convict": "kənvˈɪkt",
    "bass": "bˈAs", "alternate": "ˈɔltəɹnət", "console": "kənsˈOl", "animate": "ˈænəmˌAt", "elaborate": "əlˈæbəɹət",
    "intimate": "ˈɪntəmət", "attribute": "ətɹˈɪbjˌut", "insert": "ɪnsˈɜɹt", "insult": "ɪnsˈʌlt",
    "supplement": "sˈʌpləmənt", "discharge": "dɪsʧˈɑɹʤ", "addict": "ˈædɪkt", "use": "jˈuz", "associate": "əsˈOsiˌAt",
    "defect": "dˈifɛkt", "digest": "dIʤˈɛst", "restart": "ɹistˈɑɹt", "progress": "pɹˈɑɡɹəs", "decrease": "dəkɹˈis",
    "row": "ɹˈW", "tear": "tˈɪɹ", "overthrow": "ˌOvəɹθɹˈO", "frustrate": "fɹˈʌstɹˌAt",
}
# The same spelling, another word. Phonemes are American; `british` adapts them.
HOMOGRAPHS = [(re.compile(pattern), sound) for pattern, sound in [
    (r"(?:hasn't|haven't|bucket and|Have you|subtitle|translation and) \b(read)\b", "ɹˈɛd"),
    (r"(?:users never|We|I often|The more you|the faster you|when they|When you|You often|voice|Dad,|kitchen\. I) \b(read)\b(?! the ideas)", "ɹˈid"),
    (r"(?:the other|helped us) \b(lives)\b", "lˈɪvz"),
    (r"\b(live)\b (?:entertainment|commentary)", "lˈIv"),
    (r"(?:come this|your ear) \b(close)\b", "klˈOs"),
    (r"which address to \b(use)\b", "jˈuz"),
    (r"(?:\b(?:get|gets|getting|got|am|is|are|not|still|you)|'m) \b(used)\b to (?:\w+ing|it|the|such|all)\b", "jˈust"),
    (r"terrible \b(row)\b", "ɹˈW"),
    (r"how you say \W(th)\b", "tˌi ˈAʧ"),
    (r"take a \b(bow)\b", "bˈW"),
    (r"\bI \b(read)\b (?:a lot|before bed|the news every|the small print|a new word)", "ɹˈid"),
    (r"shows a small \b(tear)\b", "tˈɛː"),
    (r"wear and \b(tear)\b", "tˈɛɹ"),
    (r"\b(That'll)\b", "ðˈætᵊl"),
    (r"shops \b(close)\b at", "klˈOz"),
    (r"\b(bass)\b (?:line|gives|down)", "bˈAs"),
    (r"(?:didn't|[Dd]id \w+) \b(use)\b to", "jˈus"),
    (r"inability to \b(delegate)\b", "dˈɛləɡˌAt"),
    (r"hard to \b(digest)\b", "dIʤˈɛst"),
    (r"made me \b(suspect)\b", "səspˈɛkt"),
    (r"brook \b(winds)\b", "wˈIndz"),
    (r"because I \b(read)\b the news", "ɹˈid"),
    (r"opened the book and \b(read)\b", "ɹˈɛd"),
    (r"job, \b(read)\b on", "ɹˈid"),
    (r"(?:husband|cream man) \b(used)\b to (?:find|stand)", "jˈust"),
    (r"was \b(used)\b to people", "jˈust"),
    (r"receipts to \b(record)\b", "ɹəkˈɔɹd"),
    (r"paper we \b(used)\b to wrap", "jˈuzd"),
    (r"(?:a mirror|Londoners were|he's) \b(used)\b to (?:meet|fog|people)", "jˈust"),
    (r"(?:She'd|cardigan and|I'd) \b(read)\b (?:two|out|that)", "ɹˈɛd"),
    (r"to the \b(bass)\b", "bˈAs"),
    (r"\b(Re)\b:", "ɹˈi"),
    (r"Saint \b(Louis)\b", "lˈuəs"),
    (r"\b(OH)\b", "ˈO"),
    (r"\b(MY)\b", "mˈI"),
    (r"\b(STAMPS)\b", "stˈæmps"),
    (r"DOING \b(IT)\b", "ˈɪt"),
    (r"\b(I'M) OK\b", "ˈIm"),
    (r"see \b(US)\b in", "ˈʌs"),
    (r"King George \b(III)\b", "ðə θˈɜɹd"),
    (r"witch \b(cursed)\b", "kˈɜɹst"),
    (r"(?<!now )(?<!camp )\b(houses)\b", "hˈWzɪz"),
]]
PARTICLES = {"ˌʌp": "ˈʌp", "ˌɔn": "ˈɔn", "dˌWn": "dˈWn"}
QUESTION = re.compile(r"(?:can|could|do|does|did|is|are|what|how|would|will|which|where|why|who) ", re.I)
WORD = re.compile(r"[^\W\d_]+(?:['-][^\W\d_]+)*")
G2P = {british: en.G2P(trf=False, british=british, fallback=None) for british in (False, True)}


def listed(word):
    """The sound of a word from LEXICON. Emily's follows from Emily."""
    word = word.lower()
    sound = LEXICON.get(word)
    if not sound and word.endswith("'s") and word[:-2] in LEXICON:
        sound = LEXICON[word[:-2]]
        sound += "ᵻz" if sound[-1] in "szʃʒʧʤ" else "s" if sound[-1] in "ptkfθ" else "z"
    return sound


def unusual(text):
    """British voices skip these phrases, because the lexicon above is American."""
    return any(map(listed, WORD.findall(text)))


CLOCK = re.compile(
    r"(?<![\d$£€,.])([01]?\d|2[0-3])\.([0-5]\d)(?![\d%]|\.\d| (?:metres|seconds|kilo|centi|per|million))( [ap]\.m(?:\.(?! [A-Z]))?)?"
)


def clock(found):
    hour, minute, half = int(found[1]), found[2], (found[3] or "").upper().replace(".", "")
    if minute == "00":
        return f"{hour}{half}" if half else f"{(hour - 1) % 12 + 1} o'clock"
    return f"{hour or 12} {'oh ' + minute[1] if minute[0] == '0' else minute}{half}"


def spoken(text):
    """Spell out what a reader would say differently from how it is written."""
    text = re.sub(r"\s*\((?:см|see)\.[^)]*\)\.?", "", text).replace("`", "").replace("(an)", "an")
    text = re.sub(r"\bSt\.? (?=[A-Z])", "Saint ", text)
    text = re.sub(r"\bCtrl\+(\w)", r"control \1", text).replace("/metrics", "slash metrics")
    text = re.sub(r"(\d)–(\d)", r"\1 to \2", re.sub(r"\b(\d+):1\b", r"\1 to 1", text))
    text = re.sub(r"\b(\d{1,2}):0(\d)\b", r"\1 oh \2", text)
    text = re.sub(r"\b(\d{1,2}):(\d\d)\b", r"\1 \2", text)
    text = CLOCK.sub(clock, text)
    text = re.sub(r"\s*\((\d+)\)(?=[\"”]?[.:,;])", r", \1", text)
    text = re.sub(r"(?<![\d$£€,.])(1[1-9]|20)([1-9]\d)(s?)(?![\d,%])", r"\1 \2\3", text)
    return re.sub(r"\b911\b", "nine one one", text.replace("8080", "80 80").replace("443", "four four three"))


def british(sound):
    return sound.replace("O", "Q").replace("u", "uː").replace("i", "iː").replace("æ", "a")


def phonemes(text, voice, headword=False):
    gb = voice.startswith("b")
    text = spoken(text)
    if headword:
        bare = text.lower()
        if bare in HEADWORDS:
            return HEADWORDS[bare] + "."
        text += "?" if QUESTION.match(text) else "."
    marks = []
    if not gb:
        marks += [(m.start(), m.end(), listed(m[0])) for m in WORD.finditer(text) if listed(m[0])]
    for pattern, sound in HOMOGRAPHS:
        marks += [(m.start(1), m.end(1), british(sound) if gb else sound) for m in pattern.finditer(text)]
    for start, end, sound in sorted(marks, reverse=True):
        text = f"{text[:start]}[{text[start:end]}](/{sound}/){text[end:]}"
    result = G2P[gb](text)[0]
    if headword and " " in result:
        words = result.rstrip(".?").split(" ")
        if len(words) <= 3 and result.endswith("."):
            result = " ".join(PARTICLES.get(word, word) for word in words) + "."
    if "❓" in result:
        raise ValueError(f"No pronunciation: {text} → {result}")
    return result
