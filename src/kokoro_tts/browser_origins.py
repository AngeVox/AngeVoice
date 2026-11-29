"""Exact browser-origin parsing, shared by configuration and authentication."""

from __future__ import annotations

import ipaddress
import re
from urllib.parse import urlsplit


def _canonical_host(parsed) -> str | None:
    host = parsed.hostname
    if parsed.scheme not in {"http", "https"} or not host or parsed.username is not None:
        return None
    if ":" in host:
        if not re.fullmatch(r"\[[0-9A-Fa-f:.]+\](?::[0-9]+)?", parsed.netloc):
            return None
        return ipaddress.IPv6Address(host).compressed
    if re.fullmatch(r"[a-zA-Z0-9.-]+(?::[0-9]+)?", parsed.netloc):
        return host.lower()
    return None


def _ambiguous_text(value: str) -> bool:
    return not value or any(ord(char) <= 32 or ord(char) == 127 for char in value) or "\\" in value


def http_origin(value: str, *, origin_header: bool = True) -> tuple[str, str, int] | None:
    """Reject ambiguous authorities before comparing scheme, host and port."""
    try:
        if _ambiguous_text(value):
            return None
        parsed = urlsplit(value)
        host = _canonical_host(parsed)
        if host is None:
            return None
        if origin_header and (parsed.path or "?" in value or "#" in value):
            return None
        port = parsed.port
        if port is not None and not 1 <= port <= 65535:
            return None
        return parsed.scheme, host, port if port is not None else (443 if parsed.scheme == "https" else 80)
    except (TypeError, ValueError):
        return None


def normalize_browser_origins(value: str) -> str:
    """Canonical comma-separated origins; never allow wildcard or URL paths."""
    if not isinstance(value, str) or len(value) > 8192:
        raise ValueError("expected comma-separated HTTP(S) origins (maximum 8192 characters)")
    origins = []
    for raw in value.split(","):
        raw = raw.strip()
        if not raw:
            continue
        origin = http_origin(raw)
        if origin is None:
            raise ValueError("expected exact scheme://host[:port] origins without paths, credentials or wildcards")
        scheme, host, port = origin
        authority = f"[{host}]" if ":" in host else host
        if port != (443 if scheme == "https" else 80):
            authority += f":{port}"
        canonical = f"{scheme}://{authority}"
        if canonical not in origins:
            origins.append(canonical)
    return ",".join(origins)
