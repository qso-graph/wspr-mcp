"""A query that fails partway must never be returned as a complete result.

ClickHouse answers 200 once rows have started streaming. When the query then
fails (wspr.live stops anything running past 15 s), the body depends on the
server's http_write_exception_in_output_format setting:

- on: the JSON is closed properly and carries an "exception" field beside the
  rows already sent. The body parses, so the rows must be refused explicitly.
- off: the error text is appended to the JSON, which no longer parses.

Both shapes are taken from a real ClickHouse 26.11 run of a query cut off by
max_execution_time.
"""

from __future__ import annotations

import io
import json

import pytest

from wspr_mcp import client as c

_EXC = (
    "Code: 159. DB::Exception: Timeout exceeded: elapsed 15001.6 ms, "
    "maximum: 15000. (TIMEOUT_EXCEEDED)"
)


class _Resp(io.BytesIO):
    def __enter__(self) -> "_Resp":
        return self

    def __exit__(self, *a: object) -> None:
        self.close()


def _answers(body: str):
    def f(*a: object, **k: object) -> _Resp:
        return _Resp(body.encode())
    return f


def _client(monkeypatch: pytest.MonkeyPatch, body: str) -> c.WSPRClient:
    monkeypatch.setattr(c.urllib.request, "urlopen", _answers(body))
    return c.WSPRClient()


def test_valid_json_with_an_exception_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    body = json.dumps({
        "meta": [{"name": "number", "type": "UInt64"}],
        "data": [{"number": str(i)} for i in range(50)],
        "rows": 50,
        "exception": _EXC,
    })
    cl = _client(monkeypatch, body)
    with pytest.raises(RuntimeError, match="stopped partway") as info:
        cl._query("SELECT 1")
    assert "TIMEOUT_EXCEEDED" in str(info.value)


def test_an_exception_appended_to_the_json_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = ",\n".join('{"number":"%d"}' % i for i in range(50))
    body = '{"meta":[{"name":"number","type":"UInt64"}],"data":[\n' + rows + "\n" + _EXC
    cl = _client(monkeypatch, body)
    with pytest.raises(RuntimeError):
        cl._query("SELECT 1")


def test_a_complete_answer_is_returned(monkeypatch: pytest.MonkeyPatch) -> None:
    body = json.dumps({"meta": [], "data": [{"n": "1"}, {"n": "2"}], "rows": 2})
    cl = _client(monkeypatch, body)
    assert cl._query("SELECT 1") == [{"n": "1"}, {"n": "2"}]
