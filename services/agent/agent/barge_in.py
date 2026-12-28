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
        #: the sentence being played when the caller cut in ("" if none)
        self.current = ""
        self.interrupted = False
        #: sentences the caller never heard because no audio could be made for them
        self.failed: list[str] = []
        #: text-to-speech timed out: don't make the caller wait for that again in this reply
        self.tts_down = False

    def sentence_done(self, sentence: str) -> None:
        self.sentences.append(sentence)
        self.partial = self.current = ""

    def progress(self, sentence: str, fraction: float) -> None:
        """``fraction`` of ``sentence``'s audio has actually been played."""
        self.current = sentence
        words = sentence.split()
        self.partial = " ".join(words[: int(len(words) * max(0.0, min(fraction, 1.0)))])

    def interrupt(self) -> None:
        self.interrupted = True

    @property
    def text(self) -> str:
        return " ".join([*self.sentences, self.partial]).strip()


def trim_to_spoken(text: str, said: list[str], spoken: SpokenText) -> str:
    """Remove from ``text`` (what the engine recorded as the reply) every sentence in
    ``said`` that the caller did not hear; a sentence cut off half way keeps the words
    that were played. Used to correct the LLM history after a barge-in."""
    heard = {s.strip() for s in spoken.sentences}
    for sentence in said:
        s = sentence.strip()
        if not s or s in heard or s not in text:
            continue
        keep = spoken.partial if s == spoken.current.strip() and spoken.partial else ""
        text = text.replace(s, f"{keep} …" if keep else "", 1)
    return " ".join(text.split())
