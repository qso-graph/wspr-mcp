"""Every value in a wspr.live query passes an allowlist; nothing is escaped.

wspr.live accepts only a bare ``query`` (its front end drops ClickHouse's
``param_<name>`` arguments and refuses POST), so values have to go inside the
SQL text. These tests capture what each tool actually sends and check that
every string literal in it is one the allowlist permits, and that a hostile
value is refused before anything is sent.
"""

from __future__ import annotations

import io
import re
import urllib.parse
from typing import Any

import pytest

import wspr_mcp.client as c

_LITERAL = re.compile(r"'([^']*)'")


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Capture the SQL of each request; answer with no rows."""
    monkeypatch.delenv("WSPR_MCP_MOCK", raising=False)
    calls: list[str] = []

    def fake_urlopen(req: Any, timeout: float = 0, context: Any = None) -> Any:
        qs = urllib.parse.urlsplit(req.full_url).query
        calls.append(dict(urllib.parse.parse_qsl(qs))["query"])

        class _Resp(io.BytesIO):
            def __enter__(self) -> _Resp:
                return self

            def __exit__(self, *a: object) -> None:
                pass

        return _Resp(b'{"data": []}')

    monkeypatch.setattr(c.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(c.WSPRClient, "_rate_limit", lambda self: None)
    return calls


def _run_every_tool(cl: c.WSPRClient) -> None:
    cl.spots(callsign="KC4AAA-2", band="20m", grid="JA00",
             min_snr=-20, max_snr=0, min_distance=100)
    cl.band_activity(hours=3)
    cl.top_beacons(band="30m", sort_by="distance")
    cl.top_spotters(band="40m")
    cl.propagation("DN13", "JO31", band="20m")       # grid pair, then the field fallback
    cl.propagation("KI7MT", "VK3GTO")                # callsign pair
    cl.propagation("KI7MT", "QF22")                  # mixed
    cl.grid_activity("FN31", band="20m")
    cl.longest_paths(band="10m", min_distance=5000)
    cl.snr_trend("NA0X", "KC4AAA-2", band="30m")


def test_every_literal_sent_is_allowlisted(sent: list[str]) -> None:
    _run_every_tool(c.WSPRClient())
    assert len(sent) >= 11
    for sql in sent:
        assert "\\" not in sql, sql
        for lit in _LITERAL.findall(sql):
            assert c._SQL_STR_RE.fullmatch(lit), (lit, sql)


@pytest.mark.parametrize("planted", ["X' OR 1=1) --", "X\\' OR 1=1", "KI7MT'", "A;DROP"])
def test_planted_injection_is_refused_before_sending(
    planted: str, sent: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """With input validation bypassed, the literal allowlist still refuses."""
    monkeypatch.setattr(c, "_validate_callsign", lambda s: s)
    with pytest.raises(ValueError):
        c.WSPRClient().spots(callsign=planted)
    with pytest.raises(ValueError):
        c.WSPRClient().propagation(planted, "KI7MT")
    assert sent == []
