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
# A share of wrong sounds. A lone word gives the recogniser no context, so it is often heard as another one.
DOUBT = {"word": 0.34}
SENTENCE = 0.1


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

    def __call__(self, audio):
        audio = np.concatenate([np.zeros(RATE // 4, np.float32), audio, np.zeros(RATE // 3, np.float32)])
        # The model works at 16 kHz.
        at = np.arange(0, len(audio) - 1, 1.5)
        audio = np.interp(at, np.arange(len(audio)), np.convolve(audio, [0.25, 0.5, 0.25], "same")).astype(np.float32)
        stream = self.model.create_stream()
        stream.accept_waveform(16000, audio)
        self.model.decode_stream(stream)
        return stream.result.text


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
    recognise, started = Recogniser(args.recogniser), time.time()
    for text, _, kind in items[part - 1::parts]:
        key = name(text)
        if key in done or not (args.folder / key).exists():
            continue
        audio, _ = soundfile.read(args.folder / key, dtype="float32")
        heard = recognise(audio)
        known[key] = [score(text, heard, kind), heard, round(len(audio) / RATE, 2)]
        if len(known) % 200 == 0:
            target.write_text(json.dumps(known, ensure_ascii=False), "utf8")
            print(f"{len(known)} files, {(time.time() - started) / 60:.1f} min", flush=True)
    target.write_text(json.dumps(known, ensure_ascii=False), "utf8")


def fix(items, args):
    """Try other speeds and voices. The person who runs this reads what is left."""
    from make import Speaker, save, silence
    part, parts = map(int, args.part.split("/"))
    threads = 2 if parts == 1 else 1
    recognise = Recogniser(args.recogniser, threads)
    speaker = Speaker(args.models / "kokoro-v1.0.onnx", args.models / "voices-v1.0.bin", threads)
    target = args.folder / f"check-fixed-{part}.json"
    found = results(args.folder)
    fixed = json.loads(target.read_text("utf8")) if target.exists() else {}
    for text, voice, kind, entry in list(doubtful(items[part - 1::parts], found)):
        best = None
        for other in dict.fromkeys((voice, "af_heart", "af_bella", "am_michael")):
            for speed in (1.0, 0.88):
                if kind == "word" and " " not in text:
                    sound = phonemes(text, other, headword=True)
                    versions = [sound, sound.rstrip(".") + "!"] if speed == 1 else [sound.rstrip("."), sound]
                    audios = [np.concatenate([silence(0.05), speaker.line(v, other, speed), silence(0.12)]) for v in versions]
                elif speed == 1:
                    audios = [] if other == voice else [speaker.say(text, other, kind)]
                else:
                    continue
                for audio in audios:
                    heard = recognise(audio)
                    result = score(text, heard, kind)
                    if best is None or result < best[0]:
                        best = result, heard, audio
            if best and best[0] == 0:
                break
        better = best and best[0] < entry[0]
        if better:
            save(best[2], args.folder / name(text))
            fixed[name(text)] = [best[0], best[1], round(len(best[2]) / RATE, 2)]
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
    parser.add_argument("--doubt", type=float, default=DOUBT["word"], help="wrong sounds that a lone word may have")
    args = parser.parse_args()
    DOUBT["word"] = args.doubt
    items = json.loads(args.texts.read_text("utf8"))
    (index if args.index else fix if args.fix else listen)(items, args)


if __name__ == "__main__":
    main()
