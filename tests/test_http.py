from email.message import Message
from urllib.error import URLError

import pytest

from astrakeys_core import http


class FakeRawResponse:
    def __init__(self, body=b"", status=200, reason="OK", content_type="application/json; charset=utf-8"):
        self._body = bytearray(body)
        self.status = status
        self.reason = reason
        self.headers = Message()
        self.headers["Content-Type"] = content_type
        self.closed = False

    def geturl(self):
        return "https://example.test/resource"

    def read(self, size=-1):
        if size is None or size < 0:
            body = bytes(self._body)
            self._body.clear()
            return body
        body = bytes(self._body[:size])
        del self._body[:size]
        return body

    def close(self):
        self.closed = True


def test_get_buffers_non_streaming_response_and_parses_json(monkeypatch):
    raw = FakeRawResponse(b'{"ready": true}')
    captured = {}

    def fake_urlopen(request, timeout):
        captured["request"] = request
        captured["timeout"] = timeout
        return raw

    monkeypatch.setattr(http, "urlopen", fake_urlopen)
    response = http.get(
        "https://example.test/resource",
        timeout=(5, 12),
        headers={"User-Agent": "AstraKeys-test"},
    )

    assert response.status_code == 200
    assert response.json() == {"ready": True}
    assert response.headers.get("Content-Type").startswith("application/json")
    assert captured["timeout"] == 12
    assert captured["request"].get_method() == "GET"
    assert captured["request"].get_header("User-agent") == "AstraKeys-test"
    assert raw.closed


def test_streaming_response_yields_chunks_and_closes_with_context(monkeypatch):
    raw = FakeRawResponse(b"abcdefgh", content_type="application/octet-stream")
    monkeypatch.setattr(http, "urlopen", lambda *_args, **_kwargs: raw)

    response = http.get("https://example.test/resource", stream=True, timeout=30)
    assert raw.closed is False
    with response:
        assert list(response.iter_content(chunk_size=3)) == [b"abc", b"def", b"gh"]
    assert raw.closed


def test_http_error_is_reported_by_raise_for_status(monkeypatch):
    raw = FakeRawResponse(b"not found", status=404, reason="Not Found")
    monkeypatch.setattr(http, "urlopen", lambda *_args, **_kwargs: raw)

    response = http.get("https://example.test/missing")
    with pytest.raises(http.HTTPError, match="404 Not Found"):
        response.raise_for_status()


def test_connection_failures_use_request_exception_hierarchy(monkeypatch):
    def fail(*_args, **_kwargs):
        raise URLError("offline")

    monkeypatch.setattr(http, "urlopen", fail)
    with pytest.raises(http.ConnectionError, match="offline"):
        http.get("https://example.test/resource", timeout=5)
