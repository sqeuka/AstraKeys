"""Small stdlib-only HTTP GET client for AstraKeys network operations.

The app only needs GET, response headers, bounded streaming reads, JSON/text
decoding, status checks, and a compact exception hierarchy. Keeping that
surface here avoids bundling requests/urllib3 and their transitive packages.
"""

from __future__ import annotations

import json
import re
from http.client import HTTPException
from typing import Any, Iterator, Mapping
from urllib.error import HTTPError as _UrllibHTTPError
from urllib.error import URLError
from urllib.request import Request, urlopen


class RequestException(OSError):
    """Base error for a failed HTTP request."""


class ConnectionError(RequestException):
    """Raised when a connection or response stream fails."""


class HTTPError(RequestException):
    """Raised when a response has an HTTP error status."""


def _timeout_value(timeout: float | tuple[float, float] | None) -> float | None:
    """Map requests-style timeout values to urllib's single socket timeout.

    urllib exposes one timeout for both connection and socket reads. For a
    requests-style pair, use the larger value so long model downloads retain
    their intended read-timeout allowance.
    """
    if timeout is None:
        return None
    if isinstance(timeout, (tuple, list)):
        values = [float(value) for value in timeout if value is not None]
        return max(values) if values else None
    return float(timeout)


class Response:
    """Small response wrapper with requests-compatible accessors used here."""

    def __init__(self, raw: Any, body: bytes | None = None) -> None:
        self._raw = raw
        self._body = body
        self.status_code = int(
            getattr(raw, "status", getattr(raw, "code", 200)) or 200
        )
        self.reason = str(
            getattr(raw, "reason", getattr(raw, "msg", "")) or ""
        )
        try:
            self.url = str(raw.geturl())
        except (AttributeError, TypeError, ValueError):
            self.url = ""

    @property
    def headers(self) -> Mapping[str, str]:
        return getattr(self._raw, "headers", None) or {}

    def __enter__(self) -> "Response":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def close(self) -> None:
        close = getattr(self._raw, "close", None)
        if callable(close):
            close()

    def _read(self, size: int = -1) -> bytes:
        try:
            return self._raw.read(size)
        except (HTTPException, OSError, TimeoutError, ValueError) as exc:
            raise ConnectionError(f"HTTP response stream failed: {exc}") from exc

    def iter_content(self, chunk_size: int = 64 * 1024) -> Iterator[bytes]:
        """Yield non-empty response chunks without buffering the whole download."""
        size = int(chunk_size)
        if size <= 0:
            raise ValueError("chunk_size must be greater than zero")
        if self._body is not None:
            for offset in range(0, len(self._body), size):
                yield self._body[offset : offset + size]
            return
        while True:
            chunk = self._read(size)
            if not chunk:
                return
            yield chunk

    @property
    def content(self) -> bytes:
        if self._body is None:
            try:
                self._body = b"".join(self.iter_content(64 * 1024))
            finally:
                self.close()
        return self._body

    @property
    def text(self) -> str:
        content_type = ""
        get_content_charset = getattr(self.headers, "get_content_charset", None)
        if callable(get_content_charset):
            charset = get_content_charset()
        else:
            charset = None
        try:
            content_type = str(self.headers.get("Content-Type", ""))
        except (AttributeError, TypeError):
            pass
        if not charset:
            match = re.search(
                r"charset\s*=\s*[\"']?([^;\"'\s]+)",
                content_type,
                flags=re.IGNORECASE,
            )
            charset = match.group(1) if match else "utf-8"
        try:
            return self.content.decode(charset, errors="replace")
        except LookupError:
            return self.content.decode("utf-8", errors="replace")

    def json(self) -> Any:
        return json.loads(self.text.lstrip("\ufeff"))

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            detail = f" {self.reason}" if self.reason else ""
            raise HTTPError(
                f"HTTP {self.status_code}{detail} for {self.url or 'request'}"
            )


def get(
    url: str,
    *,
    stream: bool = False,
    timeout: float | tuple[float, float] | None = None,
    headers: Mapping[str, str] | None = None,
) -> Response:
    """Perform an HTTP GET with redirects, TLS verification and optional streaming.

    Non-streaming responses are consumed and closed before returning, while
    streaming responses stay open until the caller closes the context manager.
    urllib uses the platform's default trusted CA store and proxy configuration.
    """
    try:
        request = Request(str(url), headers=dict(headers or {}), method="GET")
        raw = urlopen(request, timeout=_timeout_value(timeout))
    except _UrllibHTTPError as response:
        # Match requests: return HTTP responses and let raise_for_status() signal.
        raw = response
    except (HTTPException, OSError, TimeoutError, TypeError, ValueError) as exc:
        raise ConnectionError(f"HTTP request failed: {exc}") from exc
    response = Response(raw)
    if not stream:
        try:
            response._body = response._read()
        finally:
            response.close()
    return response
