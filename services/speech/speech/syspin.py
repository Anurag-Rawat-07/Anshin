"""Female voices from the SYSPIN project (IISc Bengaluru), one VITS model per language.

Anshin speaks with a woman's voice in Kannada, Hindi and English. The models are
TorchScript exports (CC-BY-4.0, ungated on Hugging Face; credited in README.md), pinned to
a commit. They are about 333 MB each, download on first start into the speech_models volume
and run on the CPU at about 0.4x real time.

The export's own ``forward`` fixes the input length at 235 tokens (a longer sentence is cut
off) and the speed at 1.0. ``synthesize`` runs the same four steps from its parts instead,
with the real length and a ``speaking_rate``, so the calmer voice for worried callers
keeps working. The steps follow Coqui VITS inference (text encoder, stochastic duration
predictor, alignment path, flow, HiFi-GAN decoder).
"""

from __future__ import annotations

import os
import re
import threading
from dataclasses import dataclass, field
from typing import Any

import numpy as np

#: language -> (Hugging Face repo, checkpoint file, pinned commit)
VOICES: dict[str, tuple[str, str, str]] = {
    "kn": (
        "SYSPIN/tts_vits_coquiai_KannadaFemale",
        "kn_female_vits_30hrs.pt",
        "19f4edcda5c36318e3606a2ca20993f27441c728",
    ),
    "hi": (
        "SYSPIN/tts_vits_coquiai_HindiFemale",
        "hi_female_vits_30hrs.pt",
        "2cddbc1f409b7b5069cd2fa3602768158088254c",
    ),
    "en": (
        "SYSPIN/tts_vits_coquiai_EnglishFemale",
        "en_female_vits_30hrs.pt",
        "bcbaddf013e443b4e7cc68f3b3b4f6fdb4874e06",
    ),
}
SAMPLE_RATE = 22050
NOISE_SCALE = 0.667  # the export's own value
PUNCTUATION = "!¡'(),-.:;¿? "


@dataclass
class SyspinVoice:
    net: Any
    ids: dict[str, int]
    blank: int
    lock: threading.Lock = field(default_factory=threading.Lock)
    sample_rate: int = SAMPLE_RATE

    @classmethod
    def load(cls, lang: str, cache_dir: str) -> SyspinVoice:
        import torch
        from huggingface_hub import hf_hub_download

        repo, ckpt, rev = VOICES[lang]
        path = hf_hub_download(repo, ckpt, revision=rev, cache_dir=cache_dir)
        chars_path = hf_hub_download(repo, "chars.txt", revision=rev, cache_dir=cache_dir)
        with open(chars_path, encoding="utf-8") as f:
            chars = f.read().strip("\n")
        # The vocabulary exactly as the model was trained: pad, punctuation, letters, blank.
        vocab = ["<PAD>", *PUNCTUATION, *chars, "<BLNK>"]
        ids = {c: i for i, c in enumerate(vocab)}  # a repeated symbol keeps its last index
        net = torch.jit.load(path, map_location="cpu").eval()
        return cls(net=net, ids=ids, blank=ids["<BLNK>"])

    def tokens(self, text: str) -> list[int]:
        """The model's cleaner (lowercase, ; and : to commas, - to space, no brackets),
        then each known character's id with a blank between them."""
        t = text.lower().replace(";", ",").replace("-", " ").replace(":", ",")
        t = re.sub(r"[<>()\[\]\"]+", "", t)
        t = re.sub(r"\s+", " ", t).strip()
        seq = [self.ids[c] for c in t if c in self.ids]
        out = [self.blank] * (2 * len(seq) + 1)
        out[1::2] = seq
        return out

    def synthesize(self, text: str, speaking_rate: float = 1.0) -> np.ndarray:
        import torch
        import torch.nn.functional as F

        seq = self.tokens(text)
        if len(seq) < 3:  # nothing the voice can read
            return np.zeros(int(0.2 * self.sample_rate), dtype=np.float32)
        net = self.net
        length_scale = 1.0 / max(0.5, min(1.5, speaking_rate))
        with self.lock, torch.no_grad():
            x = torch.tensor([seq])
            h, x_mask, m, logs = net.text_encoder(x, torch.tensor([x.shape[1]]))
            w = torch.exp(net.duration_predictor(h, x_mask)) * x_mask * length_scale
            w_ceil = torch.ceil(w)
            y_len = torch.clamp_min(w_ceil.sum([1, 2]), 1).long()
            t_y = int(y_len.max())
            y_mask = (torch.arange(t_y).unsqueeze(0) < y_len.unsqueeze(1)).float().unsqueeze(1)
            mask = (x_mask * y_mask.transpose(1, 2)).transpose(1, 2)  # batch, text, frames
            cum = torch.cumsum(w_ceil.squeeze(1), 1)
            path = (torch.arange(t_y).view(1, 1, -1) < cum.unsqueeze(-1)).float()
            path = path - F.pad(path, [0, 0, 1, 0])[:, :-1]  # each frame -> one character
            attn = (path * mask).transpose(1, 2)
            m_p = torch.matmul(attn, m.transpose(1, 2)).transpose(1, 2)
            logs_p = torch.matmul(attn, logs.transpose(1, 2)).transpose(1, 2)
            z_p = m_p + torch.randn_like(m_p) * torch.exp(logs_p) * NOISE_SCALE
            z = net.flow(z_p, y_mask) * y_mask
            wav = net.waveform_decoder(z).squeeze().numpy()
        return wav.astype(np.float32)


def model_name(lang: str) -> str:
    return VOICES[lang][0]


def cache_dir(models_dir: str) -> str:
    return os.path.join(models_dir, "hf")
