"""Normalize OpenAI-compatible API bases and pasted endpoint URLs."""

from urllib.parse import urlsplit, urlunsplit


def normalize_base_url(value: str) -> str:
    """Keep gateway path prefixes; accept a base or a full API endpoint."""
    url = urlsplit(value.strip())
    if url.scheme not in ("http", "https") or not url.hostname:
        raise ValueError("base_url must start with http:// or https:// and include a host")
    if url.query or url.fragment:
        raise ValueError("base_url must not contain a query string or fragment")
    path = url.path.rstrip("/")
    for suffix in ("/chat/completions", "/models"):
        if path.endswith(suffix):
            path = path[:-len(suffix)]
            break
    return urlunsplit((url.scheme, url.netloc, path, "", ""))
