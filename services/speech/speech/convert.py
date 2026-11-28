"""Make a Whisper checkpoint loadable by faster-whisper.

* Stock sizes (``small``, ``tiny``...) and repos that already ship CTranslate2 weights
  (``model.bin``) are returned as-is.
* Plain transformers fine-tunes (e.g. ``vasista22/whisper-kannada-small``) are downloaded
  once, converted with ``ct2-transformers-converter --quantization int8``, and cached in the
  ``speech_models`` volume (``/models/ct2/<org>--<name>``). The source download is deleted
  after a successful conversion. Later starts load the cached copy with no network.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
from pathlib import Path

log = logging.getLogger("anshin.speech.convert")

MODELS_DIR = Path(os.getenv("MODELS_DIR", "/models"))
SOURCE_FILES = [
    "config.json",
    "generation_config.json",
    "pytorch_model.bin",
    "model.safetensors",
    "preprocessor_config.json",
    "tokenizer_config.json",
    "tokenizer.json",
    "vocab.json",
    "merges.txt",
    "normalizer.json",
    "added_tokens.json",
    "special_tokens_map.json",
]


def ct2_dir(model_id: str) -> Path:
    return MODELS_DIR / "ct2" / model_id.replace("/", "--")


def ensure_ct2(model_id: str) -> str:
    """Return a name or path that ``faster_whisper.WhisperModel`` can load."""
    if "/" not in model_id:
        return model_id  # stock size: faster-whisper downloads Systran CT2 weights itself
    out = ct2_dir(model_id)
    if (out / "model.bin").exists() and (out / "tokenizer.json").exists():
        return str(out)

    from huggingface_hub import list_repo_files, snapshot_download

    files = list_repo_files(model_id)
    if "model.bin" in files:
        return model_id  # already CTranslate2

    src = MODELS_DIR / "hf-src" / model_id.replace("/", "--")
    tmp = out.with_name(out.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    log.info("downloading %s for conversion", model_id)
    snapshot_download(model_id, local_dir=src, allow_patterns=SOURCE_FILES)
    copy = [f for f in ("preprocessor_config.json",) if (src / f).exists()]
    cmd = [
        "ct2-transformers-converter",
        "--model",
        str(src),
        "--output_dir",
        str(tmp),
        "--quantization",
        "int8",
    ]
    if copy:
        cmd += ["--copy_files", *copy]
    log.info("converting %s to CTranslate2 int8", model_id)
    subprocess.run(cmd, check=True, capture_output=True, text=True)

    # faster-whisper needs tokenizer.json; fine-tunes often ship only vocab + merges.
    from transformers import WhisperTokenizerFast

    WhisperTokenizerFast.from_pretrained(src).save_pretrained(tmp)
    shutil.rmtree(out, ignore_errors=True)
    tmp.rename(out)
    shutil.rmtree(src, ignore_errors=True)
    return str(out)
