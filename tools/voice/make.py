"""Record every phrase of texts.json into a folder of MP3 files.

    python tools/voice/make.py texts.json audio --part 1/4

Files that already exist are kept, so an interrupted run continues. See README.md.
"""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import time

import numpy as np
import onnxruntime
from kokoro_onnx import Kokoro

sys.path[:0] = [str(Path(__file__).resolve().parents[2]), str(Path(__file__).resolve().parent)]
from pronounce import phonemes, unusual  # noqa: E402
from service.voice import name  # noqa: E402

RATE = 24000
LIMIT = 330  # phonemes in one go; the model accepts 510 but keeps a steadier pace below that
SPEAKERS = {"A": "af_heart", "B": "am_michael"}
AMERICAN = "af_bella"
# The model blurs the first consonant of a recording: «fish» sounds like «vish».
# So a lone word follows «Here is the next word on the list.», which is then cut off.
LEAD = "hˈɪɹ ɪz ðə nˈɛkst wˈɜɹd ɑn ðə lˈɪst. "
FRAME = RATE // 200


def silence(seconds):
    return np.zeros(int(RATE * seconds), np.float32)


def trim(audio, floor=0.012):
    """Cut the quiet edges, but keep the soft beginning and end of a word."""
    loud = np.flatnonzero(np.abs(audio) > floor * max(1e-6, float(np.abs(audio).max())) / 0.6)
    if not len(loud):
        raise ValueError("Silence")
    return audio[max(0, loud[0] - RATE // 25):loud[-1] + RATE // 12]


def quiet(audio):
    """True for every 5 ms of silence."""
    peaks = np.array([np.abs(audio[i:i + FRAME]).max() for i in range(0, len(audio) - FRAME, FRAME)])
    return peaks < 0.012 * peaks.max()


def level(audio, target=0.095):
    """The same loudness for all voices."""
    frames = np.abs(audio)
    speech = audio[frames > 0.1 * frames.max()]
    gain = target / float(np.sqrt(np.mean(speech ** 2)))
    return audio * min(gain, 0.97 / float(frames.max()))


def chunks(text):
    """Whole sentences, joined while they are short enough for one breath of the model."""
    group = ""
    for sentence in re.split(r'(?<=[.!?])\s+(?=[A-Z"\'0-9])', text):
        if group and len(group) + len(sentence) > LIMIT * 0.8:
            yield group
            group = sentence
        else:
            group = f"{group} {sentence}".strip()
    yield group


def turns(text, voice):
    """Two people talk in cards written as `A: … B: …`."""
    parts = re.split(r"\b([AB]): ", text)
    if len(parts) < 5 or parts[0]:
        return [(voice, text)]
    return [(SPEAKERS[who], line.strip()) for who, line in zip(parts[1::2], parts[2::2])]


class Speaker:
    def __init__(self, model, voices, threads=1):
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = threads
        options.inter_op_num_threads = 1
        session = onnxruntime.InferenceSession(str(model), options, providers=["CPUExecutionProvider"])
        self.model = Kokoro.from_session(session, str(voices))

    def raw(self, sound, voice, speed):
        return np.asarray(self.model.create(sound, voice=voice, speed=speed, is_phonemes=True)[0], np.float32)

    def line(self, sound, voice, speed=1.0):
        return level(trim(self.raw(sound, voice, speed)))

    def word(self, sound, voice, speed=1.0):
        audio = self.raw(LEAD + sound, voice, speed)
        still = quiet(audio)
        edges = np.flatnonzero(np.diff(still.astype(int))) + 1
        # The pause before the word is longer than any pause inside of a word.
        pauses = [(end - start, start, end) for start, end in zip(edges, edges[1:]) if still[start]]
        length, start, end = max(pauses, default=(0, 0, 0))
        if length < 16:
            return self.line(sound, voice, speed)
        # A soft consonant may begin below the threshold, so keep a part of the pause.
        return level(trim(audio[max(start + 4, end - 10) * FRAME:], 0.006))

    def say(self, text, voice, kind):
        if kind == "word":
            sound = phonemes(text, voice, headword=True)
            pieces = [self.word(sound, voice)]
        else:
            pieces = []
            for speaker, part in turns(text, voice):
                if speaker[0] == "b" and unusual(text):
                    speaker = AMERICAN
                for chunk in chunks(part):
                    pieces += [silence(0.32)] if pieces else []
                    pieces.append(self.line(phonemes(chunk, speaker), speaker))
        return np.concatenate([silence(0.05), *pieces, silence(0.12)])


def save(audio, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    draft = path.with_suffix(".part")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(RATE), "-ac", "1", "-i", "-",
                    "-c:a", "libmp3lame", "-b:a", "48k", "-f", "mp3", str(draft)],
                   input=audio.astype("<f4").tobytes(), check=True)
    draft.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("texts", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--models", type=Path, default=Path("."), help="folder with the two Kokoro files")
    parser.add_argument("--part", default="1/1", help="for several processes at once, such as 2/4")
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()
    part, parts = map(int, args.part.split("/"))
    items = json.loads(args.texts.read_text("utf8"))[part - 1::parts]
    speaker = Speaker(args.models / "kokoro-v1.0.onnx", args.models / "voices-v1.0.bin")
    started, made, seconds = time.time(), 0, 0
    for number, (text, voice, kind) in enumerate(items, 1):
        path = args.folder / name(text)
        if path.exists():
            continue
        try:
            audio = speaker.say(text, voice, kind)
        except ValueError as error:
            print("SKIPPED", text, error, flush=True)
            continue
        save(audio, path)
        made, seconds = made + 1, seconds + len(audio) / RATE
        if made % 100 == 0 or made == args.limit:
            print(f"{number}/{len(items)}, {seconds / 60:.1f} min of speech in {(time.time() - started) / 60:.1f} min", flush=True)
        if made == args.limit:
            break


if __name__ == "__main__":
    main()
