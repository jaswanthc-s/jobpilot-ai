"""Fill a job application form in a real, visible browser on the owner's laptop.

Why this exists: Claude in Chrome cannot attach files from disk. Playwright can
(`set_input_files`), so this helper opens the application, fills what it is sure
of, attaches the verified approved PDF, and then hands the window to the owner.

Rules it follows (from the project spec):
- It never clicks Submit. The owner reviews the filled form and clicks it.
- It never solves CAPTCHAs, never signs in, never types passwords or codes.
- It never guesses: a field is filled only from the profile, an approved saved
  answer, or the owner-approved `form_answers.json` for this job. Everything else
  is left empty and listed.
- The resume comes only from `artifacts.upload_check` (this job's approved file,
  checksum verified), never from a folder by recency.
- Page text is untrusted: it is matched against fixed patterns, never followed.

The pure parts (`plan`, `match_option`, `confirmation_text`) have no browser
dependency so they can be tested without Playwright.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from . import answers

# --------------------------------------------------------------------------- scanning

SCAN_JS = r"""
() => {
  const clean = s => (s || '').replace(/[\*✱]/g, '').replace(/\s+/g, ' ').trim();
  const visible = el => {
    const r = el.getBoundingClientRect(); const cs = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none';
  };
  const byIds = ids => (ids || '').split(/\s+/).map(i => document.getElementById(i)).filter(Boolean)
                          .map(e => e.innerText).join(' ');
  const labelOf = el => {
    if (el.id) { const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`); if (l) return l.innerText; }
    if (el.getAttribute('aria-labelledby')) { const t = byIds(el.getAttribute('aria-labelledby')); if (t.trim()) return t; }
    if (el.getAttribute('aria-label')) return el.getAttribute('aria-label');
    const wrap = el.closest('label'); if (wrap) return wrap.innerText;
    // Nearest ancestor (up to 4 levels) that has text besides this control.
    let p = el.parentElement;
    for (let i = 0; i < 4 && p; i++, p = p.parentElement) {
      const t = (p.innerText || '').trim(); if (t) return t.split('\n')[0];
    }
    return el.getAttribute('placeholder') || el.name || '';
  };
  const requiredOf = (el, label) => el.required || el.getAttribute('aria-required') === 'true'
                                    || /[\*✱]/.test(label || '');
  const fields = []; let n = 0; const seenGroups = new Set();
  const controls = document.querySelectorAll('input, textarea, select');
  for (const el of controls) {
    const type = (el.type || el.tagName).toLowerCase();
    if (['hidden', 'submit', 'button', 'image', 'reset', 'search', 'password'].includes(type)) continue;
    if ((el.name || '').startsWith('g-recaptcha') || (el.name || '').startsWith('h-captcha')) continue;
    if (el.closest('[aria-hidden="true"]') && type !== 'file') continue;
    if (type === 'radio' || type === 'checkbox') {
      // Group by fieldset / radiogroup / name.
      const grp = el.closest('fieldset, [role="radiogroup"], [role="group"]');
      const key = grp ? 'g:' + (grp.dataset.jpg || (grp.dataset.jpg = 'g' + (n++))) : 'n:' + el.name;
      if (seenGroups.has(key)) continue; seenGroups.add(key);
      const members = grp ? [...grp.querySelectorAll(`input[type="${type}"]`)]
                          : [...document.querySelectorAll(`input[type="${type}"][name="${CSS.escape(el.name)}"]`)];
      const options = members.map(m => {
        const id = 'jp' + (n++); m.dataset.jp = id;
        let t = '';
        if (m.id) { const l = document.querySelector(`label[for="${CSS.escape(m.id)}"]`); if (l) t = l.innerText; }
        if (!t && m.closest('label')) t = m.closest('label').innerText;
        if (!t) t = m.getAttribute('aria-label') || m.value || '';
        return {id, text: clean(t)};
      });
      let q = '';
      if (grp) {
        const lg = grp.querySelector('legend');
        q = lg ? lg.innerText : (grp.getAttribute('aria-labelledby') ? byIds(grp.getAttribute('aria-labelledby'))
                                  : (grp.getAttribute('aria-label') || ''));
      }
      if (!q.trim()) {
        // Walk up until an ancestor has text beyond the option labels.
        let p = (grp || el).parentElement; const optSet = new Set(options.map(o => o.text));
        for (let i = 0; i < 5 && p; i++, p = p.parentElement) {
          const rest = (p.innerText || '').split('\n').filter(l => clean(l) && !optSet.has(clean(l))).join(' ');
          if (clean(rest).length > 2) { q = rest; break; }
        }
      }
      if (type === 'checkbox' && members.length === 1 && !q.trim()) q = options[0].text;
      const rawQ = q;
      fields.push({id: options.length ? options[0].id.replace(/^jp/, 'grp') : 'grp' + (n++),
                   kind: type, label: clean(rawQ).slice(0, 500), options,
                   required: members.some(m => m.required) || /[\*✱]/.test(rawQ) ||
                             (grp && grp.getAttribute('aria-required') === 'true')});
      continue;
    }
    const isFile = type === 'file';
    if (!isFile && !visible(el)) continue;
    const id = 'jp' + (n++); el.dataset.jp = id;
    const label = labelOf(el);
    const f = {id, kind: el.getAttribute('role') === 'combobox' ? 'combobox' : (el.tagName === 'SELECT' ? 'select'
               : (el.tagName === 'TEXTAREA' ? 'textarea' : type)),
               label: clean(label).slice(0, 500), required: requiredOf(el, label), options: []};
    if (el.tagName === 'SELECT') f.options = [...el.options].filter(o => o.value !== '')
                                              .map(o => ({id: o.value, text: clean(o.text)}));
    if (isFile) {
      // File inputs are often hidden; take the label of their field block.
      const blk = el.closest('[class*="field"], li, .form-group, div');
      if (!f.label && blk) f.label = clean((blk.innerText || '').split('\n')[0]).slice(0, 200);
      f.accept = el.accept || '';
    }
    fields.push(f);
  }
  const submit = [...document.querySelectorAll('button, input[type=submit]')]
     .filter(b => /submit|apply/i.test(b.innerText || b.value || '')).map(b => clean(b.innerText || b.value));
  const bodyText = (document.body.innerText || '').slice(0, 20000);
  const captcha = !!document.querySelector('iframe[src*="recaptcha"][src*="bframe"], iframe[src*="hcaptcha"], ' +
                                           'iframe[src*="challenges.cloudflare"]');
  return {fields, submit, captcha, bodyText};
}
"""

# --------------------------------------------------------------------------- planning

STANDARD: list[tuple[str, str]] = [
    (r"\bfirst name\b|\bgiven name\b", "first"),
    (r"\blast name\b|\bfamily name\b|\bsurname\b", "last"),
    (r"\bmiddle name\b", "middle"),
    (r"\bpreferred (first )?name\b", "preferred"),
    (r"^(full |legal )?name$|^your name$|\bfull name\b|\blegal name\b", "full"),
    (r"\be-?mail\b", "email"),
    (r"\bphone\b|\bmobile\b|\bcell\b", "phone"),
    (r"^(current )?location$|\bcity\b|where are you (currently )?(located|based)|^address$", "location"),
    (r"\blinkedin\b", "linkedin"),
    (r"\bgithub\b", "github"),
    (r"\bportfolio\b|\bpersonal (web)?site\b|^website$", "portfolio"),
    (r"^(current )?(company|employer)$|\bcurrent (company|employer)\b", "employer"),
    (r"^(current )?(job )?title$|\bcurrent (job )?title\b", "title"),
]
TEXT_KINDS = {"text", "email", "tel", "url", "textarea", "number", "combobox"}
RESUME_RE = re.compile(r"\bresume\b|\bcv\b|résumé", re.I)
COVER_RE = re.compile(r"cover letter", re.I)
AUTOFILL_RE = re.compile(r"autofill|auto-fill|parse", re.I)


@dataclass
class Action:
    field_id: str
    kind: str
    label: str
    value: str
    source: str              # profile:<key> | saved | form_answers | resume
    option_id: str | None = None


@dataclass
class Plan:
    actions: list[Action] = field(default_factory=list)
    unresolved: list[dict] = field(default_factory=list)   # {label, kind, required, reason, options}
    skipped: list[dict] = field(default_factory=list)      # optional fields left empty on purpose


def profile_values(applicant: dict) -> dict[str, str | None]:
    full = applicant.get("legal_name") or ""
    parts = full.split()
    return {
        "full": full or None,
        "first": parts[0] if parts else None,
        "last": parts[-1] if len(parts) > 1 else None,
        "middle": " ".join(parts[1:-1]) or None if len(parts) > 2 else None,
        "preferred": applicant.get("preferred_name") or (parts[0] if parts else None),
        "email": applicant.get("email"), "phone": applicant.get("phone"),
        "location": applicant.get("location"), "linkedin": applicant.get("linkedin_url"),
        "github": applicant.get("github_url"), "portfolio": applicant.get("portfolio_url"),
        "employer": applicant.get("current_employer"), "title": applicant.get("current_title"),
    }


def standard_key(label: str) -> str | None:
    low = label.lower().strip()
    if len(low) > 80:       # long sentences are questions, not contact fields
        return None
    for rx, key in STANDARD:
        if re.search(rx, low):
            return key
    return None


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def match_option(answer: str, options: list[dict]) -> dict | None:
    """Exactly one option must match: same text, or the option starts with the answer word(s)."""
    a = _norm(answer)
    exact = [o for o in options if _norm(o["text"]) == a]
    if len(exact) == 1:
        return exact[0]
    starts = [o for o in options if _norm(o["text"]).startswith(a + " ") or _norm(o["text"]).startswith(a + ",")]
    return starts[0] if len(starts) == 1 else None


def load_form_answers(path: Path | None) -> dict[str, str]:
    if not path or not path.exists():
        return {}
    data = json.loads(path.read_text("utf-8"))
    return {answers.question_key(q): str(a) for q, a in data.items()}


def plan(fields: list[dict], pack: dict, conn=None, form_answers: dict[str, str] | None = None) -> Plan:
    form_answers = form_answers or {}
    prof = profile_values(pack["applicant"])
    job = pack["job"]
    upload = pack["upload"]
    out = Plan()

    def miss(f, reason):
        entry = {"label": f["label"], "kind": f["kind"], "required": f["required"], "reason": reason,
                 "options": [o["text"] for o in f.get("options", [])][:20]}
        (out.unresolved if f["required"] else out.skipped).append(entry)

    for f in fields:
        label, kind = f["label"], f["kind"]
        if kind == "file":
            if AUTOFILL_RE.search(label):
                out.skipped.append({"label": label, "kind": kind, "required": False,
                                    "reason": "autofill-from-resume would overwrite checked fields", "options": []})
            elif COVER_RE.search(label):
                miss(f, "cover letter: only if the owner provides one")
            elif RESUME_RE.search(label) or (not label and "pdf" in f.get("accept", "")):
                if upload.get("ok") and upload.get("path"):
                    out.actions.append(Action(f["id"], kind, label, upload["path"], "resume"))
                else:
                    miss(f, "approved resume not available: " + "; ".join(upload.get("problems") or []))
            else:
                miss(f, "unknown file upload")
            continue
        key = standard_key(label) if kind in TEXT_KINDS else None
        if key:
            val = prof.get(key)
            if val:
                out.actions.append(Action(f["id"], kind, label, val, f"profile:{key}"))
            else:
                miss(f, f"profile has no {key}")
            continue
        # A question: approved saved answer first, then this job's owner-approved answers.
        val, source = None, None
        if conn is not None and label:
            r = answers.lookup(conn, question=label, job_id=job["id"], company=job["company"])
            if r.answer is not None and not r.needs_confirmation:
                val, source = r.answer, "saved"
            elif r.answer is not None:
                miss(f, f"saved answer needs confirmation ({r.reason})")
                continue
        if val is None and label:
            fa = form_answers.get(answers.question_key(label))
            if fa is not None:
                val, source = fa, "form_answers"
        if val is None:
            miss(f, "no approved answer")
            continue
        if kind in ("radio", "select") or (kind == "checkbox" and len(f["options"]) > 1):
            opt = match_option(val, f["options"])
            if opt is None:
                miss(f, f"approved answer {val!r} matches none or several of the options")
                continue
            out.actions.append(Action(f["id"], kind, label, opt["text"], source, opt["id"]))
        elif kind == "checkbox":
            if _norm(val) in ("yes", "true", "checked", "i agree", "agree"):
                out.actions.append(Action(f["id"], kind, label, "checked", source, f["options"][0]["id"]))
            else:
                out.skipped.append({"label": label, "kind": kind, "required": f["required"],
                                    "reason": f"approved answer is {val!r}: left unchecked", "options": []})
        else:
            out.actions.append(Action(f["id"], kind, label, val, source))
    # Attach files first: some portals re-render or prefill fields after an upload.
    out.actions.sort(key=lambda a: a.kind != "file")
    return out


# --------------------------------------------------------------------------- confirmation

CONFIRM_PATTERNS = [
    r"thank(s| you) for (your )?appl(ying|ication)",
    r"(your )?application (has been|was) (successfully )?(submitted|received)",
    r"we('ve| have) received your application",
    r"application submitted",
    r"successfully applied",
]


def confirmation_text(body: str) -> str | None:
    """Return the sentence that confirms submission, or None. Matching only; never acted on."""
    for line in (body or "").splitlines():
        low = line.lower()
        if any(re.search(p, low) for p in CONFIRM_PATTERNS):
            return line.strip()[:200]
    return None


def application_url(url: str) -> str:
    """Ashby and Lever put the form on a sub-page; Greenhouse shows it on the job page."""
    u = urlparse(url)
    host, path = u.netloc.lower(), u.path.rstrip("/")
    if host.endswith("ashbyhq.com") and not path.endswith("/application"):
        return f"{u.scheme}://{u.netloc}{path}/application"
    if host.endswith("lever.co") and not path.endswith("/apply"):
        return f"{u.scheme}://{u.netloc}{path}/apply"
    return url


# --------------------------------------------------------------------------- browser


def apply_actions(page, actions: list[Action]) -> list[dict]:
    """Perform the planned actions. Returns problems (field, error) for anything that failed."""
    problems = []
    for a in actions:
        target = a.option_id if a.kind in ("radio", "checkbox") else a.field_id
        sel = f'[data-jp="{target}"]'
        try:
            loc = page.locator(sel).first
            if a.kind == "file":
                loc.set_input_files(a.value)
            elif a.kind in ("radio", "checkbox"):
                el_id = loc.get_attribute("id")
                lab = page.locator(f'label[for="{el_id}"]') if el_id else None
                for attempt in ("label", "force", "js"):
                    try:
                        if attempt == "label" and lab is not None and lab.count():
                            lab.first.click(timeout=3000)
                        elif attempt == "force":
                            loc.check(force=True, timeout=3000)
                        elif attempt == "js":
                            loc.evaluate("el => el.click()")
                    except Exception:
                        continue
                    if loc.is_checked():
                        break
            elif a.kind == "select":
                loc.select_option(value=a.option_id)
            elif a.kind == "combobox":
                _fill_combobox(page, loc, a.value)
            else:
                loc.fill(a.value)
        except Exception as e:  # leave it for the owner, keep going
            problems.append({"label": a.label, "error": f"{type(e).__name__}: {str(e)[:160]}"})
    return problems


def _fill_combobox(page, loc, value: str) -> None:
    """Type, then pick the one suggestion that contains the value (Ashby/Greenhouse location, selects)."""
    tries = [value, value.split(",")[0]]
    for text in tries:
        loc.click()
        loc.fill(text)
        page.wait_for_timeout(1200)
        opts = page.locator('[role="option"]')
        texts = [t.strip() for t in opts.all_inner_texts()]
        hits = [i for i, t in enumerate(texts) if _norm(value) in _norm(t) or _norm(t) in _norm(value)]
        if not hits:
            hits = [i for i, t in enumerate(texts) if _norm(text) and _norm(t).startswith(_norm(text))]
        if len(hits) >= 1:
            opts.nth(hits[0]).click()
            return
    raise RuntimeError(f"no suggestion matched {value!r}")


VERIFY_JS = r"""
(ids) => ids.map(([id, kind]) => {
  const el = document.querySelector(`[data-jp="${id}"]`);
  if (!el) return [id, null];
  if (kind === 'file') return [id, el.files && el.files.length ? el.files[0].name : ''];
  if (kind === 'radio' || kind === 'checkbox') return [id, el.checked ? 'checked' : ''];
  if (kind === 'select') return [id, el.value];
  return [id, el.value];
})
"""


def verify(page, actions: list[Action]) -> list[dict]:
    """Read the page back. A field that does not hold what was planned is reported."""
    key = lambda a: a.option_id if a.kind in ("radio", "checkbox") else a.field_id  # noqa: E731
    ids = [[key(a), a.kind] for a in actions]
    got = dict(page.evaluate(VERIFY_JS, ids))
    bad = []
    for a in actions:
        v = got.get(key(a))
        if a.kind == "file":
            ok = v == Path(a.value).name
        elif a.kind in ("radio", "checkbox"):
            ok = v == "checked"
        elif a.kind == "select":
            ok = v == a.option_id
        elif a.kind == "combobox":
            ok = bool(v)
        else:
            ok = (v or "").strip() == a.value.strip()
        if not ok:
            bad.append({"label": a.label, "expected": Path(a.value).name if a.kind == "file" else a.value[:60],
                        "found": (v or "")[:60]})
    return bad


@dataclass
class FillResult:
    url: str
    filled: list[dict]
    unresolved: list[dict]
    skipped: list[dict]
    problems: list[dict]
    captcha: bool
    submit_button: list[str]


def fill_page(page, pack: dict, conn=None, form_answers: dict[str, str] | None = None) -> FillResult:
    page.set_default_timeout(8000)
    scan = page.evaluate(SCAN_JS)
    p = plan(scan["fields"], pack, conn, form_answers)
    problems = apply_actions(page, p.actions)
    page.wait_for_timeout(500)
    problems += verify(page, p.actions)
    filled = [{"label": a.label[:80], "value": (Path(a.value).name if a.kind == "file" else a.value)[:80],
               "source": a.source} for a in p.actions]
    return FillResult(page.url, filled, p.unresolved, p.skipped, problems, scan["captcha"], scan["submit"])


def wait_for_confirmation(page, timeout_s: int = 3600, poll_s: float = 2.0) -> str | None:
    """Watch the page while the owner reviews and submits. Returns the confirmation line, or None."""
    end = time.time() + timeout_s
    while time.time() < end:
        try:
            if page.is_closed():
                return None
            hit = confirmation_text(page.evaluate("() => document.body ? document.body.innerText : ''"))
            if hit:
                return hit
            page.wait_for_timeout(int(poll_s * 1000))
        except Exception:
            return None  # window closed or navigated away mid-check
    return None
