from __future__ import annotations

from typing import Optional
from urllib.parse import urlparse


def normalize_proxy_url(raw: str) -> str:
    value = raw.strip()
    if not value:
        return value
    if "://" in value:
        return value
    if "@" in value:
        return f"socks5://{value}"
    parts = value.split(":")
    if len(parts) == 2:
        host, port = parts
        return f"socks5://{host}:{port}"
    if len(parts) == 4:
        host, port, user, password = parts
        return f"socks5://{user}:{password}@{host}:{port}"
    return f"socks5://{value}"


_PROXY_DEFAULT_PORTS = {"socks4": 1080, "socks5": 1080, "http": 8080}


def build_proxy_dict(raw: str) -> Optional[dict]:
    value = normalize_proxy_url(raw)
    if not value:
        return None
    parsed = urlparse(value)
    port = parsed.port or _PROXY_DEFAULT_PORTS.get((parsed.scheme or "").lower())
    if not (parsed.scheme and parsed.hostname and port):
        return None
    proxy = {
        "scheme": parsed.scheme,
        "hostname": parsed.hostname,
        "port": port,
    }
    if parsed.username:
        proxy["username"] = parsed.username
    if parsed.password:
        proxy["password"] = parsed.password
    return proxy
