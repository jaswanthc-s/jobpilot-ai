"""Polite HTTP client for discovery.

Rules enforced here, not left to callers:
- identifying User-Agent, timeouts, no cookies, no login;
- robots.txt is checked for sites that are not documented public APIs;
- 401/403/429 or a CAPTCHA page raise SourceRestricted, and the run for that
  source stops immediately (it is never retried in the same run).
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
import urllib.robotparser
from urllib.parse import urlsplit

USER_AGENT = "JobPilot-personal/0.1 (single-user job search assistant; low-rate)"
_CAPTCHA_MARKERS = ("captcha", "are you a robot", "verify you are human", "cf-challenge", "datadome")


class SourceRestricted(RuntimeError):
    """The site refused or challenged us. Do not retry this run."""


class SourceFailed(RuntimeError):
    """Network or format problem. Safe to retry next run."""


class Http:
    def __init__(self, min_interval: float = 1.0, timeout: float = 30.0):
        self.min_interval = min_interval
        self.timeout = timeout
        self._last: dict[str, float] = {}
        self._robots: dict[str, urllib.robotparser.RobotFileParser] = {}

    def allowed_by_robots(self, url: str) -> bool:
        parts = urlsplit(url)
        base = f"{parts.scheme}://{parts.netloc}"
        rp = self._robots.get(base)
        if rp is None:
            rp = urllib.robotparser.RobotFileParser()
            try:
                body = self._raw(base + "/robots.txt", check=False).decode("utf-8", "replace")
                rp.parse(body.splitlines())
            except SourceRestricted:
                rp.parse(["User-agent: *", "Disallow: /"])
            except Exception:
                rp.parse([])  # no readable robots.txt: no stated restrictions
            self._robots[base] = rp
        return rp.can_fetch(USER_AGENT, url)

    def get_json(self, url: str, *, check_robots: bool = False):
        return json.loads(self.get_text(url, check_robots=check_robots))

    def get_text(self, url: str, *, check_robots: bool = False) -> str:
        if check_robots and not self.allowed_by_robots(url):
            raise SourceRestricted(f"robots.txt disallows {url}")
        body = self._raw(url).decode("utf-8", "replace")
        low = body[:5000].lower()
        if "<html" in low and any(m in low for m in _CAPTCHA_MARKERS):
            raise SourceRestricted(f"challenge page at {url}")
        return body

    def _raw(self, url: str, check: bool = True) -> bytes:
        host = urlsplit(url).netloc
        wait = self.min_interval - (time.monotonic() - self._last.get(host, 0))
        if wait > 0:
            time.sleep(wait)
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json, text/html;q=0.9"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 429):
                raise SourceRestricted(f"HTTP {e.code} from {host}") from e
            raise SourceFailed(f"HTTP {e.code} from {host}") from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise SourceFailed(f"{type(e).__name__}: {e}") from e
        finally:
            self._last[host] = time.monotonic()
