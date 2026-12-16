from email.message import EmailMessage

from jobpilot import email_inbox as ei


def raw(sender, subject, body):
    m = EmailMessage()
    m["From"], m["Subject"], m["Date"] = sender, subject, "Tue, 15 Dec 2026 18:00:00 -0600"
    m.set_content(body)
    return m.as_bytes()


class FakeImap:
    def __init__(self, host):
        self.calls, self.readonly = [], None
        self.msgs = {b"1": raw("no-reply@greenhouse-mail.io", "Thank you for applying to Acme", "We have received your application."),
                     b"2": raw("Workday <noreply@myworkday.com>", "Verify your email", "Your verification code is 482913.")}

    def login(self, a, p): self.calls.append("login")
    def select(self, box, readonly=False): self.readonly = readonly; self.calls.append("select")
    def uid(self, cmd, *args):
        self.calls.append(cmd + " " + " ".join(str(a) for a in args if a))
        if cmd == "SEARCH":
            return "OK", [b"1 2"]
        return "OK", [(b"x", self.msgs[args[0]])]
    def logout(self): pass
    def store(self, *a): raise AssertionError("must never modify the mailbox")
    def expunge(self): raise AssertionError("must never delete")


def test_fetch_is_read_only_and_classifies():
    holder = {}
    def factory(host):
        holder["imap"] = FakeImap(host)
        return holder["imap"]
    msgs = ei.fetch_recent(imap_factory=factory, credentials=("me@example.com", "abcdabcdabcdabcd"))
    imap = holder["imap"]
    assert imap.readonly is True
    assert all("PEEK" in c for c in imap.calls if c.startswith("FETCH"))
    cats = {m.subject: m.category for m in msgs}
    assert cats["Thank you for applying to Acme"] == "confirmation"
    assert cats["Verify your email"] == "verification"
    code = ei.extract_code(next(m for m in msgs if m.category == "verification"))
    assert code == "482913"


def test_classify_interview_and_rejection():
    assert ei.classify("acme.com", "Interview availability", "") == "interview"
    assert ei.classify("acme.com", "Your application", "Unfortunately we will not move forward") == "rejection"


def test_app_password_format_checked(monkeypatch):
    import sys, types
    fake = types.SimpleNamespace(set_password=lambda *a: None, get_password=lambda *a: None)
    monkeypatch.setitem(sys.modules, "keyring", fake)
    import pytest
    with pytest.raises(ValueError):
        ei.save_credentials("me@example.com", "short")
    ei.save_credentials("me@example.com", "abcd efgh ijkl mnop")
