"""Barge-in bookkeeping: what the caller actually heard.

When the caller starts speaking while Anshin talks, playback stops immediately (the
speaker task is cancelled and the LiveKit audio queue cleared). Only words that were
played are kept in the transcript record (``turn.reply`` with ``interrupted=true``).
Safety HIGH uses the same path to stop mid-sentence.
"""

from __future__ import annotations


class SpokenText:
    def __init__(self) -> None:
        self.sentences: list[str] = []
        self.partial = ""
        self.interrupted = False

    def sentence_done(self, sentence: str) -> None:
        self.sentences.append(sentence)
        self.partial = ""

    def progress(self, sentence: str, fraction: float) -> None:
        """``fraction`` of ``sentence``'s audio has been queued for playback."""
        words = sentence.split()
        self.partial = " ".join(words[: int(len(words) * max(0.0, min(fraction, 1.0)))])

    def interrupt(self) -> None:
        self.interrupted = True

    @property
    def text(self) -> str:
        return " ".join([*self.sentences, self.partial]).strip()
