"""Listen to the recordings with a speech recogniser and write the list the app reads.

    python tools/voice/check.py texts.json audio --recogniser parakeet --part 1/4
    python tools/voice/check.py texts.json audio --fix --models models
    python tools/voice/check.py texts.json audio --index

The first command compares every file with its text and keeps the results in audio/check-*.json.
The second one records doubtful phrases again in several ways and keeps the best version.
The third one writes audio/index.json. See README.md.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import time

import numpy as np
import soundfile

sys.path[:0] = [str(Path(__file__).resolve().parents[2]), str(Path(__file__).resolve().parent)]
from pronounce import phonemes  # noqa: E402
from service.voice import clean, name  # noqa: E402

RATE = 24000
# A share of wrong sounds in a sentence. For a lone word it is the share of attempts to understand it that failed:
# out of context the recogniser hears one word as another, so the word is also put at the end of three sentences.
DOUBT = {"word": 0.25}
SENTENCE = 0.1
CARRIERS = ("The next word is", "Please write down the word", "I said")
VOICES = ("af_bella", "am_michael", "af_sarah", "am_fenrir", "af_heart", "am_puck", "af_kore")


def low_pass(size=95, edge=7600):
    """For 24 to 16 kHz. A simpler filter dulls f, s and th, and the recogniser mixes them up."""
    window = np.sinc(2 * edge / (2 * RATE) * (np.arange(size) - (size - 1) / 2)) * np.kaiser(size, 8)
    return (window / window.sum() * 2).astype(np.float32)


def sounds(text, headword=False):
    try:
        text = phonemes(re.sub(r"\b[AB]: ", "", text), "af_heart", headword)
    except ValueError:
        return ""
    # Weak vowels depend on the pace of speech, so they count as one sound.
    return re.sub(r"[^\w]|[ˈˌː]", "", text).translate(str.maketrans({"ᵊ": "ə", "ᵻ": "ə", "ɪ": "ə", "ʌ": "ə", "ɾ": "t", "T": "t"}))


def distance(a, b):
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        last, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            last, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, last + (x != y))
    return row[-1]


def score(text, heard, kind):
    # The recogniser writes "six dollars" as "that$6", without a space.
    heard = re.sub(r"(?<=\w)\$", " $", heard)
    letters = [re.sub("[^a-z]", "", t.lower()) for t in (text, heard)]
    if letters[0] == letters[1]:
        return 0.0
    a, b = sounds(text, kind == "word"), sounds(heard, kind == "word") if heard.strip() else ""
    if heard.strip() and not (a and b):
        # The recogniser made up a word. Its spelling still shows how close it was.
        a, b = letters
    return round(distance(a, b) / max(1, len(a)), 3)


class Recogniser:
    def __init__(self, folder, threads=1):
        import sherpa_onnx
        self.model = sherpa_onnx.OfflineRecognizer.from_transducer(
            encoder=str(folder / "encoder.int8.onnx"), decoder=str(folder / "decoder.int8.onnx"),
            joiner=str(folder / "joiner.int8.onnx"), tokens=str(folder / "tokens.txt"),
            model_type="nemo_transducer", num_threads=threads)

        self.filter = low_pass()

    def __call__(self, audio):
        audio = np.concatenate([np.zeros(RATE // 4, np.float32), audio, np.zeros(RATE // 3, np.float32)])
        # The model works at 16 kHz.
        dense = np.zeros(len(audio) * 2, np.float32)
        dense[::2] = audio
        audio = np.convolve(dense, self.filter, "same")[::3].astype(np.float32)
        stream = self.model.create_stream()
        stream.accept_waveform(16000, audio)
        self.model.decode_stream(stream)
        return stream.result.text


class Judge:
    """Decides how well a recording can be understood."""

    def __init__(self, recognise, speaker):
        self.recognise = recognise
        self.carriers = [(np.concatenate([speaker.line(phonemes(text, "af_heart"), "af_heart"),
                                          np.zeros(RATE // 8, np.float32)]), len(text.split())) for text in CARRIERS]

    def __call__(self, text, audio, kind, limit=2.0):
        """The share of errors and what was heard. Stops as soon as the result can't be better than the limit."""
        heard = self.recognise(audio)
        if kind != "word":
            return score(text, heard, kind), heard
        variants, failed = [heard], int(score(text, heard, kind) > 0)
        total = len(self.carriers) + 1
        for carrier, words in self.carriers:
            if failed / total >= limit:
                break
            heard = " ".join(re.findall(r"[\w'-]+", self.recognise(np.concatenate([carrier, audio])))[words:])
            variants.append(heard)
            failed += score(text, heard, kind) > 0
        return round(failed / total, 3), " | ".join(variants)


def load(args, threads=1):
    from make import Speaker
    speaker = Speaker(args.models / "kokoro-v1.0.onnx", args.models / "voices-v1.0.bin", threads)
    return speaker, Judge(Recogniser(args.recogniser, threads), speaker)


def results(folder):
    found = {}
    for path in sorted(folder.glob("check-*.json")):
        found.update(json.loads(path.read_text("utf8")))
    return found


def doubtful(items, found):
    for text, voice, kind in items:
        entry = found.get(name(text))
        if entry and entry[0] > DOUBT.get(kind, SENTENCE):
            yield text, voice, kind, entry


def listen(items, args):
    part, parts = map(int, args.part.split("/"))
    done, known = results(args.folder), {}
    target = args.folder / f"check-{part}.json"
    if target.exists():
        known = json.loads(target.read_text("utf8"))
    (_, judge), started = load(args), time.time()
    for text, _, kind in items[part - 1::parts]:
        key = name(text)
        if key in done or not (args.folder / key).exists():
            continue
        audio, _ = soundfile.read(args.folder / key, dtype="float32")
        known[key] = [*judge(text, audio, kind), round(len(audio) / RATE, 2)]
        if len(known) % 200 == 0:
            target.write_text(json.dumps(known, ensure_ascii=False), "utf8")
            print(f"{len(known)} files, {(time.time() - started) / 60:.1f} min", flush=True)
    target.write_text(json.dumps(known, ensure_ascii=False), "utf8")


def fix(items, args):
    """Try other speeds and voices. The person who runs this reads what is left."""
    from make import save, silence
    part, parts = map(int, args.part.split("/"))
    speaker, judge = load(args, 2 if parts == 1 else 1)
    target, take = args.folder / f"check-fixed-{part}.json", args.folder / f"take-{part}.mp3"
    found = results(args.folder)
    fixed = json.loads(target.read_text("utf8")) if target.exists() else {}
    for text, voice, kind, entry in list(doubtful(items[part - 1::parts], found)):
        best = [entry[0]]
        # A character of a conversation or a story must not change from a man to a woman for one phrase.
        voices = [v for v in VOICES if kind not in ("dialogue", "story") or v[1] == voice[1]]
        for speed in (1.0, 0.88):
            for other in dict.fromkeys((voice, *voices)):
                if best[0] == 0 or speed != 1 and kind != "word":
                    break
                if other == voice and speed == 1:
                    continue
                if kind == "word":
                    sound = phonemes(text, other, headword=True)
                    audio = np.concatenate([silence(0.05), speaker.word(sound, other, speed), silence(0.12)])
                else:
                    try:
                        audio = speaker.say(text, other, kind)
                    except ValueError:
                        # A British and an American voice don't know the same words.
                        continue
                # MP3 changes quiet sounds a little, so listen to what the learner will get.
                save(audio, take)
                audio, _ = soundfile.read(take, dtype="float32")
                result, heard = judge(text, audio, kind, best[0])
                if result < best[0]:
                    best = [result, heard, round(len(audio) / RATE, 2)]
                    (args.folder / name(text)).parent.mkdir(parents=True, exist_ok=True)
                    take.replace(args.folder / name(text))
        better = len(best) > 1
        if better:
            fixed[name(text)] = best
            target.write_text(json.dumps(fixed, ensure_ascii=False), "utf8")
        now = best if better else entry
        if now[0] > DOUBT.get(kind, SENTENCE):
            print(f"{now[0]:.2f} {kind}: {text!r} is heard as {now[1]!r}", flush=True)


def index(items, args):
    lengths, marks, missing = {}, {}, []
    for text, _, _ in items:
        path = args.folder / name(text)
        if path.exists():
            lengths[name(text)] = round(soundfile.info(path).duration, 2)
            # The mark goes into the address, so a new take replaces the one that a browser has kept.
            marks[name(text)] = hashlib.sha256(path.read_bytes()).hexdigest()[:8]
        else:
            missing.append(clean(text))
    draft = args.folder / "index.part"
    draft.write_text(json.dumps({key: [lengths[key], marks[key]] for key in lengths}, separators=(",", ":")), "utf8")
    draft.replace(args.folder / "index.json")
    size = sum((args.folder / key).stat().st_size for key in lengths)
    print(f"{len(lengths)} recordings, {sum(lengths.values()) / 3600:.1f} hours, {size / 1e6:.0f} MB, {len(missing)} missing")
    for text in missing[:20]:
        print("  no recording:", text)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("texts", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--recogniser", type=Path, default=Path("parakeet"), help="folder with the Parakeet files")
    parser.add_argument("--models", type=Path, default=Path("."), help="folder with the two Kokoro files")
    parser.add_argument("--part", default="1/1")
    parser.add_argument("--fix", action="store_true")
    parser.add_argument("--index", action="store_true")
    parser.add_argument("--doubt", type=float, default=DOUBT["word"], help="share of failed attempts to understand a lone word")
    args = parser.parse_args()
    DOUBT["word"] = args.doubt
    items = json.loads(args.texts.read_text("utf8"))
    (index if args.index else fix if args.fix else listen)(items, args)


if __name__ == "__main__":
    main()
