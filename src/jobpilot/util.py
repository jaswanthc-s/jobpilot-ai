from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


def now() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime | None = None) -> str:
    return (dt or now()).astimezone(timezone.utc).isoformat(timespec="seconds")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(normalize_space(text).encode("utf-8"))


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def normalize_space(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


_COMPANY_SUFFIXES = re.compile(
    r"\b(inc|incorporated|llc|ltd|limited|corp|corporation|co|company|plc|gmbh|lp|llp)\b\.?", re.I
)


def norm_company(name: str) -> str:
    s = (name or "").lower().replace("&", " and ")
    s = _COMPANY_SUFFIXES.sub(" ", s)
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return normalize_space(s)


def norm_title(title: str) -> str:
    s = (title or "").lower()
    s = re.sub(r"\b(sr|snr)\b\.?", "senior", s)
    s = re.sub(r"\b(jr)\b\.?", "junior", s)
    s = re.sub(r"\bml\b", "machine learning", s)
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return normalize_space(s)


def norm_location(loc: str | None) -> str | None:
    if not loc:
        return None
    s = re.sub(r"[^a-z0-9, ]+", " ", loc.lower())
    s = re.sub(r"\b(united states|usa|us)\b", "", s)
    return normalize_space(s).strip(", ") or None


# Query parameters that only track the click and never identify the vacancy.
_TRACKING_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "gh_src", "lever-source",
    "source", "src", "ref", "refid", "trk", "trackingid", "mode", "iis", "iisn", "codes",
}


def canonical_url(url: str | None) -> str | None:
    if not url:
        return None
    parts = urlsplit(url.strip())
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    host = parts.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    path = re.sub(r"/+$", "", parts.path) or "/"
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=False)
             if k.lower() not in _TRACKING_PARAMS]
    query.sort()
    return urlunsplit(("https", host, path, urlencode(query), ""))
