"""Bounded retry on Arctic's transient refusals (ASK-6537). No network.

Arctic Shift answers HTTP 422 {"error": "Timeout. Maybe slow down a bit"} on
roughly 1 in 6 to 3 in 10 calls, for any query shape (measured 2026-12-04 and
2026-12-13). With no retry every caller failed on weather, and ASK-6727 nearly
"fixed" it by dropping sort=asc, which would have truncated all_comments.
"""
from __future__ import annotations

import io
import json
import sys
import urllib.error
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PLUGIN_ROOT))

from reddit_arctic import transport as t  # noqa: E402


class _Resp:
    def __init__(self, payload):
        self._b = json.dumps(payload).encode()

    def read(self):
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _http(code, body=b'{"data":null,"error":"Timeout. Maybe slow down a bit"}'):
    return urllib.error.HTTPError("https://arctic/x", code, "x", {}, io.BytesIO(body))


def scripted(*steps):
    """An opener that plays `steps` in order: an int is an HTTP error code, a
    dict is a 200 body. Records how many calls it took."""
    calls = []

    def opener(req, timeout=None):
        step = steps[len(calls)]
        calls.append(req.full_url)
        if isinstance(step, int):
            raise _http(step)
        return _Resp(step)

    opener.calls = calls
    return opener


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    slept = []
    monkeypatch.setattr(t, "_sleep", slept.append, raising=False)
    return slept


def test_one_422_then_200_returns_data(no_sleep):
    op = scripted(422, {"data": [{"id": "a"}]})
    assert t._get_json("https://arctic/x", 5, _opener=op) == {"data": [{"id": "a"}]}
    assert len(op.calls) == 2
    assert len(no_sleep) == 1


@pytest.mark.parametrize("code", [422, 429, 502, 503, 504])
def test_each_transient_code_is_retried(code):
    op = scripted(code, {"data": []})
    assert t._get_json("https://arctic/x", 5, _opener=op) == {"data": []}


def test_persistent_422_still_raises_after_three_attempts(no_sleep):
    op = scripted(422, 422, 422, {"data": []})
    with pytest.raises(urllib.error.HTTPError) as e:
        t._get_json("https://arctic/x", 5, _opener=op)
    assert e.value.code == 422
    assert len(op.calls) == t.MAX_ATTEMPTS == 3
    assert len(no_sleep) == 2          # no sleep after the last attempt


def test_a_real_client_error_is_not_retried():
    # 400 is Arctic saying the query is wrong ("'after' must be a valid date").
    # Retrying it only delays the same answer.
    op = scripted(400, {"data": []})
    with pytest.raises(urllib.error.HTTPError):
        t._get_json("https://arctic/x", 5, _opener=op)
    assert len(op.calls) == 1


def test_comments_survives_one_throttle():
    op = scripted(422, {"data": [{"id": "c1", "created_utc": 1}]})
    assert t.comments("abc", _opener=op) == [{"id": "c1", "created_utc": 1}]


def test_comments_still_raises_on_a_persistent_throttle():
    op = scripted(422, 422, 422)
    with pytest.raises(t.RedditFetchFailed):
        t.comments("abc", _opener=op)


def test_the_get_seam_retries_too():
    # PR 1152 review: competitive_intel passes `_get=fetch_json`, a raw urlopen
    # that raises HTTPError on 422. That seam must retry like the opener seam.
    calls = []

    def get(url):
        calls.append(url)
        if len(calls) == 1:
            raise _http(422)
        return {"data": [{"id": "c1", "created_utc": 1}]}

    assert t.comments("abc", _get=get) == [{"id": "c1", "created_utc": 1}]
    assert len(calls) == 2
