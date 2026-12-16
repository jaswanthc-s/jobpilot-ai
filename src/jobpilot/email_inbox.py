"""Read-only access to the job-search Gmail inbox over IMAP.

- The app password lives only in the OS credential store (Windows Credential
  Manager via ``keyring``); it is never written to a file, log or database.
- The mailbox is opened with EXAMINE (read-only): nothing is deleted, moved,
  flagged or marked as read.
- Verification codes are returned in memory to the caller and never stored.
"""
from __future__ import annotations

import email
import imaplib
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.header import decode_header, make_header
from email.utils import parseaddr, parsedate_to_datetime

SERVICE = "JobPilot-Gmail"
IMAP_HOST = "imap.gmail.com"

ATS_SENDER_DOMAINS = (
    "greenhouse.io", "greenhouse-mail.io", "lever.co", "hire.lever.co", "ashbyhq.com", "myworkday.com",
    "myworkdayjobs.com", "smartrecruiters.com", "oraclecloud.com", "icims.com", "amazon.jobs", "amazon.com",
    "apple.com", "microsoft.com", "google.com", "meta.com", "metacareers.com", "jpmchase.com", "oracle.com",
    "salesforce.com", "walmart.com", "servicenow.com", "linkedin.com", "wellfound.com", "ycombinator.com",
    "workatastartup.com",
)

CATEGORY_RULES = [
    ("verification", re.compile(r"\b(verify|verification|confirm your (email|account)|activation|one[- ]time|security code|passcode)\b", re.I)),
    ("rejection", re.compile(r"\b(not (to )?(move|moving) forward|other candidates|unfortunately|regret to inform|position has been filled)\b", re.I)),
    ("interview", re.compile(r"\b(interview|phone screen|schedule a (call|chat)|onsite)\b", re.I)),
    ("confirmation", re.compile(r"\b(application (received|submitted|confirmation)|thank(s| you) for (applying|your application|your interest)|we('ve| have) received your application)\b", re.I)),
    ("interview", re.compile(r"\b(your availability|next steps? (in|of) the (process|interview))\b", re.I)),
    ("job_alert", re.compile(r"\b(job alert|new jobs?|jobs? (for|matching) you|recommended jobs?)\b", re.I)),
]
CODE = re.compile(r"(?<!\d)(\d{6}|\d{4}|\d{8})(?!\d)")


@dataclass
class Message:
    uid: str
    sender: str
    sender_domain: str
    subject: str
    received_at: datetime | None
    category: str
    body_text: str


def save_credentials(address: str, app_password: str) -> None:
    import keyring  # imported lazily: only needed on the laptop
    pw = app_password.replace(" ", "")
    if len(pw) != 16 or not pw.isalpha():
        raise ValueError("a Gmail app password is 16 letters (spaces optional)")
    keyring.set_password(SERVICE, "address", address)
    keyring.set_password(SERVICE, address, pw)


def _credentials() -> tuple[str, str]:
    import keyring
    address = keyring.get_password(SERVICE, "address")
    pw = keyring.get_password(SERVICE, address) if address else None
    if not address or not pw:
        raise RuntimeError("email not set up: run `jobpilot email setup`")
    return address, pw


def classify(sender_domain: str, subject: str, body: str) -> str:
    text = f"{subject}\n{body[:3000]}"
    for name, pattern in CATEGORY_RULES:
        if pattern.search(text):
            return name
    if any(sender_domain.endswith(d) for d in ATS_SENDER_DOMAINS):
        return "ats_other"
    return "other"


def extract_code(msg: Message) -> str | None:
    """Return a likely one-time code from a verification message, in memory only."""
    if msg.category != "verification":
        return None
    m = CODE.search(msg.subject) or CODE.search(msg.body_text[:2000])
    return m.group(1) if m else None


def _text(part) -> str:
    payload = part.get_payload(decode=True) or b""
    text = payload.decode(part.get_content_charset() or "utf-8", "replace")
    if part.get_content_type() == "text/html":
        text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def parse(uid: str, raw: bytes) -> Message:
    m = email.message_from_bytes(raw)
    _, addr = parseaddr(m.get("From", ""))
    domain = addr.rsplit("@", 1)[-1].lower() if "@" in addr else ""
    subject = str(make_header(decode_header(m.get("Subject", ""))))
    try:
        received = parsedate_to_datetime(m.get("Date")) if m.get("Date") else None
    except (TypeError, ValueError):
        received = None
    body = ""
    for part in (m.walk() if m.is_multipart() else [m]):
        if part.get_content_type() in ("text/plain", "text/html") and not part.get_filename():
            body = _text(part)
            if part.get_content_type() == "text/plain":
                break
    return Message(uid, addr.lower(), domain, subject, received, classify(domain, subject, body), body)


def fetch_recent(since: timedelta = timedelta(days=2), *, imap_factory=imaplib.IMAP4_SSL,
                 credentials=None, limit: int = 200) -> list[Message]:
    address, pw = credentials or _credentials()
    conn = imap_factory(IMAP_HOST)
    try:
        conn.login(address, pw)
        conn.select("INBOX", readonly=True)  # EXAMINE: never changes the mailbox
        day = (datetime.now(timezone.utc) - since).strftime("%d-%b-%Y")
        typ, data = conn.uid("SEARCH", None, f"(SINCE {day})")
        uids = (data[0] or b"").split()[-limit:]
        out = []
        for uid in uids:
            typ, parts = conn.uid("FETCH", uid, "(BODY.PEEK[])")  # PEEK: does not mark as read
            raw = next((p[1] for p in parts if isinstance(p, tuple)), None)
            if raw:
                out.append(parse(uid.decode(), raw))
        return out
    finally:
        try:
            conn.logout()
        except Exception:
            pass
