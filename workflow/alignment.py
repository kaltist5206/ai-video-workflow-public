"""Optional local acoustic verification of Mandarin field positions."""

import difflib
from functools import lru_cache
from pathlib import Path
from threading import Lock

lock = Lock()


@lru_cache(maxsize=1)
def recognizer(directory):
    import sherpa_onnx

    root = Path(directory)
    return sherpa_onnx.OfflineRecognizer.from_sense_voice(
        model=str(root / "model.int8.onnx"),
        tokens=str(root / "tokens.txt"),
        language="zh",
        use_itn=False,
        num_threads=2,
    )


def recognize(raw, directory, rate=48000):
    import numpy as np

    audio = np.frombuffer(raw, dtype="<i2").astype("float32") / 32768
    with lock:
        model = recognizer(directory)
        stream = model.create_stream()
        stream.accept_waveform(rate, audio)
        model.decode_stream(stream)
        result = stream.result
        return result.text, list(result.tokens), list(result.timestamps)


def locate(text, tokens, starts):
    # Only attach timestamps to matching spoken characters; unknowns retain phrase timing.
    indexes = [i for i, ch in enumerate(text) if ch.isalnum()]
    chars = []
    times = []
    for token, start in zip(tokens, starts):
        for ch in token:
            if ch.isalnum():
                chars.append(ch.lower())
                times.append(start)
    mapped = [None] * len(text)
    for a, b, n in difflib.SequenceMatcher(
        None, "".join(text[i].lower() for i in indexes), "".join(chars), autojunk=False
    ).get_matching_blocks():
        for k in range(n):
            mapped[indexes[a + k]] = times[b + k]
    return mapped
