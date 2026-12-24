"""Optional offline Mandarin voice; install sherpa-onnx and provide the Melo model directory."""

import hashlib
import math
import os
import re
import wave
from functools import lru_cache
from pathlib import Path
from threading import Lock

MODEL_FILES = (
    "model.onnx",
    "tokens.txt",
    "lexicon.txt",
    "date.fst",
    "number.fst",
    "phone.fst",
    "new_heteronym.fst",
)
lock = Lock()


BUNDLED = Path(__file__).resolve().parents[1] / "runtime" / "voice"


def local_readings(text):
    """The bundled speech lexicon drops '+' and lacks common protocol abbreviations."""
    readings = {}
    for term, spoken in (("C++", "C plus plus"), ("HTTP", "H T T P"), ("HTTPS", "H T T P S")):
        matches = re.findall(r"(?<![a-zA-Z0-9_])" + re.escape(term) + r"(?![a-zA-Z0-9_+])", text)
        # Replacements in the shared speech path apply to all occurrences.
        if matches and len(matches) == text.count(term):
            readings[term] = spoken
    return readings


def local_ready():
    import importlib.util

    root = Path(os.environ.get("LOCAL_TTS_DIR") or BUNDLED).expanduser()
    return all((root / name).is_file() for name in MODEL_FILES) and all(
        importlib.util.find_spec(name) for name in ("sherpa_onnx", "numpy")
    )


def model_dir():
    root = Path(os.environ.get("LOCAL_TTS_DIR") or BUNDLED).expanduser()
    if not all((root / name).is_file() for name in MODEL_FILES):
        raise ValueError("请把 LOCAL_TTS_DIR 指向解压后的 vits-melo-tts-zh_en 目录。")
    # Use an ASCII relative path for Windows native libraries when launched from a Chinese directory.
    if root == BUNDLED and Path.cwd() == BUNDLED.parents[1]:
        return Path("runtime/voice")
    return root.resolve()


@lru_cache(maxsize=128)
def hash_file(path, size, modified):
    with open(path, "rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def model_signature():
    root = model_dir()
    files = [root / name for name in MODEL_FILES]
    return tuple(hash_file(str(p), p.stat().st_size, p.stat().st_mtime_ns) for p in files)


@lru_cache(maxsize=1)
def load_model(root, signature):
    try:
        import sherpa_onnx as sherpa
    except ImportError as exc:
        raise ValueError("本地中文配音需要安装 sherpa-onnx。") from exc
    vits = sherpa.OfflineTtsVitsModelConfig(
        model=str(root / "model.onnx"),
        tokens=str(root / "tokens.txt"),
        lexicon=str(root / "lexicon.txt"),
    )
    config = sherpa.OfflineTtsConfig(
        model=sherpa.OfflineTtsModelConfig(vits=vits, num_threads=2),
        rule_fsts=",".join(str(root / name) for name in MODEL_FILES if name.endswith(".fst")),
    )
    if not config.validate():
        raise ValueError("本地配音模型文件不完整。")
    return sherpa.OfflineTts(config)


def speed():
    try:
        value = float(os.getenv("LOCAL_TTS_SPEED") or "0.94")
    except ValueError:
        value = 0
    if not math.isfinite(value) or not 0.5 <= value <= 2.0:
        raise ValueError("LOCAL_TTS_SPEED 请设置为 0.5 到 2 之间的数字")
    return value


def synthesize(text, output):
    rate = speed()
    text = text.translate(
        str.maketrans({"“": "", "”": "", "「": "", "」": "", "：": "，", "；": "，", ";": "，"})
    )
    if not any(ch.isalnum() for ch in text):
        raise ValueError("配音语句缺少可朗读的文字，请检查独立标点")
    with lock:
        tts = load_model(model_dir(), model_signature())
        result = tts.generate(text, sid=0, speed=rate)
    import numpy as np

    samples = np.asarray(result.samples).clip(-1, 1)
    if not samples.size or not np.isfinite(samples).all():
        raise ValueError("本地配音没有生成音频。")
    with wave.open(str(output), "wb") as out:
        out.setparams((1, 2, result.sample_rate, 0, "NONE", "not compressed"))
        out.writeframes((samples * 32767).astype("<i2").tobytes())
