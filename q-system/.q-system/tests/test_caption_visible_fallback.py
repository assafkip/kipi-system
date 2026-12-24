#!/usr/bin/env python3
"""An empty or rate-limited caption answer falls back to a visible session.

Lesson: caption-apis-block-headless-calls-a-visible-browser-session-still-works

A caption endpoint can answer HTTP 200 with an empty body, or throttle the
cheap call outright. The fallback is not another automated context; it is the
real headful session browser_session.py already owns. Both fetchers are
injected here, so this suite never opens a browser or touches the network.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SESSION_PY = HERE.parent / "scripts" / "browser_session.py"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def session():
    return _load(SESSION_PY, "browser_session_caption_fallback")


def _direct(text, error=None):
    calls = []

    def fetch(url):
        calls.append(url)
        return text, error

    fetch.calls = calls
    return fetch


def _browser(text, error=None):
    calls = []

    def fetch(profile_dir, url, timeout_ms=None):
        calls.append((profile_dir, url, timeout_ms))
        return text, error

    fetch.calls = calls
    return fetch


def test_a_full_direct_answer_stays_on_the_cheap_path(session):
    direct = _direct('{"captions":"full"}')
    browser = _browser("<html>full captions</html>")

    result = session.fetch_with_visible_fallback(
        "research-yt", "https://example.test/captions", direct,
        browser_fetch=browser)

    assert result == ('{"captions":"full"}', None, "direct")
    assert browser.calls == []


@pytest.mark.parametrize("text,error", [
    ("", None),
    ("   ", None),
    (None, None),
    ("rate limited", "HTTP 429"),
    (None, "HTTP 429"),
])
def test_empty_or_rate_limited_direct_answers_use_the_visible_session(
        session, text, error):
    direct = _direct(text, error)
    browser = _browser("<html>full captions</html>")

    result = session.fetch_with_visible_fallback(
        "research-yt", "https://example.test/captions", direct,
        browser_fetch=browser)

    assert result == ("<html>full captions</html>", None, "visible")
    assert browser.calls == [
        ("research-yt", "https://example.test/captions",
         session.DEFAULT_TIMEOUT_MS)]


def test_a_failed_visible_fetch_is_returned_not_hidden(session):
    direct = _direct("")
    browser = _browser(None, "TimeoutError: navigation timed out")

    text, error, source = session.fetch_with_visible_fallback(
        "research-yt", "https://example.test/captions", direct,
        browser_fetch=browser)

    assert text is None
    assert "TimeoutError" in error
    assert source == "visible"