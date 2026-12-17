#!/usr/bin/env python3
"""A reference text is embedded once per model snapshot, then read back (ASK-7300).

Founder, 2026-12-17, verbatim: "That is a massive amount of time for posts."

Measured that day on the live content engine: each authorship score spawned a fresh LUAR
worker that re-embedded every banded exemplar, about 110 s per score, several per draft, while
a worker with nothing to re-embed finished in about 7 s. `encode` runs one forward pass per
text with a single-document episode, so a text's vector does not depend on what else is in
the call. Reading it back is the same number, not an approximation of it.
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from voiceloop import luar_scorer  # noqa: E402


class _Counting(luar_scorer.TransformersBackend):
    """The real cache path, with the model forward replaced by a counted fake."""

    def __init__(self, commit="abc123"):
        super().__init__()
        self.forwarded = []
        self._commit = commit

    def _load(self):
        self._model = object()
        self._tok = lambda texts, **_kw: texts[0]

    def _snapshot(self):
        return self._commit

    def _vector(self, enc):
        self.forwarded.append(enc)
        return [float(len(enc)), 1.0]


def test_a_text_is_embedded_once_then_read_back(tmp_path, monkeypatch):
    monkeypatch.setenv("KIPI_LUAR_VECTOR_CACHE", str(tmp_path))
    first = _Counting()
    a = first.encode(["one text", "two texts"])
    second = _Counting()
    b = second.encode(["two texts", "three", "one text"])
    assert first.forwarded == ["one text", "two texts"]
    assert second.forwarded == ["three"], "a cached text was embedded again"
    assert b == [a[1], [5.0, 1.0], a[0]], "order or values changed on the way back"


def test_a_new_model_snapshot_never_reads_the_old_vectors(tmp_path, monkeypatch):
    """The negative self-test: a cache keyed on the text alone would pass the test above."""
    monkeypatch.setenv("KIPI_LUAR_VECTOR_CACHE", str(tmp_path))
    _Counting(commit="old").encode(["one text"])
    newer = _Counting(commit="new")
    newer.encode(["one text"])
    assert newer.forwarded == ["one text"]


def test_no_known_snapshot_means_no_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("KIPI_LUAR_VECTOR_CACHE", str(tmp_path))
    _Counting(commit=None).encode(["one text"])
    again = _Counting(commit=None)
    again.encode(["one text"])
    assert again.forwarded == ["one text"]
    assert not os.listdir(tmp_path)
