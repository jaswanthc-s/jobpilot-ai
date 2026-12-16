"""One-page PDF resume in the base resume's layout (Carlito = Calibri metrics, Letter).

The layout is computed first (line wrapping, heights), then spacing is stretched or
tightened within fixed limits so the page is full. If the text cannot fit or cannot fill
the page within those limits, nothing is rendered and the result says how many lines to
cut or add, so the wording gets fixed instead of the typography being distorted.
"""
from __future__ import annotations

import io
from dataclasses import dataclass, field
from pathlib import Path

from reportlab.lib.pagesizes import LETTER
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

from .resume_spec import SEP, ResumeDoc

FONT_DIR = Path(__file__).parent / "fonts"
REG, BOLD, ITAL = "Carlito", "Carlito-Bold", "Carlito-Italic"

PAGE_W, PAGE_H = LETTER
MARGIN_X = 49.0
TOP = 34.0
BOTTOM = 36.0
TEXT_W = PAGE_W - 2 * MARGIN_X
DOT_X = 70.0
BULLET_X = 85.0
BULLET_W = PAGE_W - MARGIN_X - BULLET_X

NAME_SIZE, CONTACT_SIZE, HEAD_SIZE, SMALL = 15.0, 8.5, 9.5, 8.5
MIN_FILL = 0.95          # below this the page counts as not full
MAX_BULLET_LINES = 2     # experience bullets: one to two lines each
ORPHAN_MAX_WORDS = 2     # a wrapped paragraph's last line needs more words than this

FONT_STEPS = (9.0, 8.8, 8.6)      # body size; 9.0 matches the base resume
LEAD_MIN, LEAD_BASE, LEAD_MAX = 1.04, 10 / 9, 1.22   # leading as a multiple of body size
BULLET_GAP_MAX = 1.6
SECTION_EXTRA_MAX = 4.0
ROLE_GAP = (5.0, 8.0, 10.0)        # min, base, max extra space between roles


def _register_fonts() -> None:
    if REG in pdfmetrics.getRegisteredFontNames():
        return
    for name, file in ((REG, "Carlito-Regular.ttf"), (BOLD, "Carlito-Bold.ttf"), (ITAL, "Carlito-Italic.ttf")):
        pdfmetrics.registerFont(TTFont(name, str(FONT_DIR / file)))


def width(text: str, font: str, size: float) -> float:
    _register_fonts()
    return pdfmetrics.stringWidth(text, font, size)


def wrap(text: str, font: str, size: float, max_w: float) -> list[str]:
    words = text.split()
    lines: list[str] = []
    cur = ""
    for w in words:
        trial = f"{cur} {w}" if cur else w
        if cur and width(trial, font, size) > max_w:
            lines.append(cur)
            cur = w
        else:
            cur = trial
    if cur:
        lines.append(cur)
    return lines


@dataclass
class Params:
    size: float = 9.0
    lead: float = 10.0
    bullet_gap: float = 0.0
    section_extra: float = 0.0
    role_gap: float = ROLE_GAP[1]


@dataclass
class RenderResult:
    ok: bool
    pdf: bytes | None
    params: Params
    fill: float
    lines: int
    overflow_pt: float = 0.0
    underfill_pt: float = 0.0
    orphans: list[str] = field(default_factory=list)
    long_skill_lines: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    def report(self) -> dict:
        return {"ok": self.ok, "font_size": self.params.size, "leading": round(self.params.lead, 2),
                "fill": round(self.fill, 3), "lines": self.lines, "overflow_pt": round(self.overflow_pt, 1),
                "underfill_pt": round(self.underfill_pt, 1), "orphans": self.orphans,
                "long_skill_lines": self.long_skill_lines, "problems": self.problems}


# ---------------------------------------------------------------- layout

@dataclass
class _Wrapped:
    summary: list[str]
    roles: list[list[list[str]]]
    projects: list[list[list[str]]]


def _wrap_all(doc: ResumeDoc, size: float) -> _Wrapped:
    return _Wrapped(
        wrap(doc.summary, REG, size, TEXT_W),
        [[wrap(b, REG, size, BULLET_W) for b in r.bullets] for r in doc.roles],
        [[wrap(b, REG, size, BULLET_W) for b in p.bullets] for p in doc.projects],
    )


def _layout(doc: ResumeDoc, w: _Wrapped, p: Params) -> tuple[list[tuple], float]:
    """Draw operations and the baseline of the last line."""
    ops: list[tuple] = []
    L, s = p.lead, p.size
    y = PAGE_H - TOP - NAME_SIZE * 0.75
    ops.append(("ctext", PAGE_W / 2, y, BOLD, NAME_SIZE, doc.name))
    y -= 17
    ops.append(("ctext", PAGE_W / 2, y, REG, CONTACT_SIZE, doc.contact))
    first = True

    def heading(title: str) -> None:
        nonlocal y, first
        y -= (14 if first else L + 3) + (0 if first else p.section_extra)
        first = False
        ops.append(("text", MARGIN_X, y, BOLD, HEAD_SIZE, title))
        ops.append(("rule", MARGIN_X, PAGE_W - MARGIN_X, y - 3))
        y -= L + 3.5

    def bullets(paras: list[list[str]]) -> None:
        nonlocal y
        for k, lines in enumerate(paras):
            if k:
                y -= L + p.bullet_gap
            ops.append(("dot", DOT_X, y + s * 0.3, s * 0.21))
            for j, line in enumerate(lines):
                if j:
                    y -= L
                ops.append(("text", BULLET_X, y, REG, s, line))

    heading("SUMMARY")
    for j, line in enumerate(w.summary):
        if j:
            y -= L
        ops.append(("text", MARGIN_X, y, REG, s, line))

    heading("EXPERIENCE")
    for i, (r, paras) in enumerate(zip(doc.roles, w.roles)):
        if i:
            y -= L + p.role_gap
        ops.append(("runs", MARGIN_X, y, [(BOLD, s, r.employer), (REG, s, SEP), (ITAL, s, r.title)]))
        ops.append(("rtext", PAGE_W - MARGIN_X, y, REG, s, r.dates))
        y -= L + 1
        bullets(paras)

    if doc.projects:
        heading("PROJECT" if len(doc.projects) == 1 else "PROJECTS")
        for i, (pr, paras) in enumerate(zip(doc.projects, w.projects)):
            if i:
                y -= L + p.role_gap
            runs = [(BOLD, s, pr.name)] + ([(REG, s, SEP), (ITAL, s, pr.subtitle)] if pr.subtitle else [])
            ops.append(("runs", MARGIN_X, y, runs))
            if pr.tech:
                ops.append(("rtext", PAGE_W - MARGIN_X, y, REG, SMALL, pr.tech))
            y -= L + 1
            bullets(paras)

    heading("EDUCATION")
    for i, e in enumerate(doc.education):
        if i:
            y -= L + 2
        runs = [(BOLD, s, e.institution)] + ([(REG, s, f"   GPA: {e.gpa}")] if e.gpa else [])
        ops.append(("runs", MARGIN_X, y, runs))
        y -= L
        ops.append(("text", MARGIN_X, y, ITAL, SMALL, e.line2))

    heading("SKILLS & CERTIFICATIONS")
    for i, (label, items) in enumerate(doc.skills):
        if i:
            y -= L
        ops.append(("runs", MARGIN_X, y, [(BOLD, s, f"{label}: "), (REG, s, items)]))
    return ops, y


def _bottom(y_last: float, size: float) -> float:
    return y_last - size * 0.25  # descender of the last line


def _fill(y_last: float, size: float) -> float:
    usable = PAGE_H - TOP - BOTTOM
    return (PAGE_H - TOP - _bottom(y_last, size)) / usable


def _fit(doc: ResumeDoc, w: _Wrapped, size: float) -> tuple[Params, float]:
    """Choose spacing for one body size. Returns params and slack (negative = overflow)."""
    def slack(p: Params) -> float:
        _, y = _layout(doc, w, p)
        return _bottom(y, p.size) - BOTTOM

    base = Params(size=size, lead=size * LEAD_BASE)
    sl = slack(base)
    if sl < 0:
        tight = Params(size=size, lead=size * LEAD_MIN, role_gap=ROLE_GAP[0])
        st = slack(tight)
        if st < 0:
            return tight, st
        # interpolate back toward base spacing as far as the page allows
        lo, hi = 0.0, 1.0
        for _ in range(30):
            mid = (lo + hi) / 2
            p = Params(size=size, lead=size * (LEAD_MIN + (LEAD_BASE - LEAD_MIN) * mid),
                       role_gap=ROLE_GAP[0] + (ROLE_GAP[1] - ROLE_GAP[0]) * mid)
            lo, hi = (mid, hi) if slack(p) >= 0 else (lo, mid)
        p = Params(size=size, lead=size * (LEAD_MIN + (LEAD_BASE - LEAD_MIN) * lo),
                   role_gap=ROLE_GAP[0] + (ROLE_GAP[1] - ROLE_GAP[0]) * lo)
        return p, slack(p)

    # stretch: leading, then gaps between bullets, then sections, then between roles
    def stretched(t: float) -> Params:
        parts = [(LEAD_BASE, LEAD_MAX), (0.0, BULLET_GAP_MAX), (0.0, SECTION_EXTRA_MAX), (ROLE_GAP[1], ROLE_GAP[2])]
        vals = [a + (b - a) * min(1.0, max(0.0, t * len(parts) - i)) for i, (a, b) in enumerate(parts)]
        return Params(size=size, lead=size * vals[0], bullet_gap=vals[1], section_extra=vals[2], role_gap=vals[3])

    full = stretched(1.0)
    if slack(full) > 0:
        return full, slack(full)
    lo, hi = 0.0, 1.0
    for _ in range(40):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if slack(stretched(mid)) >= 0 else (lo, mid)
    p = stretched(lo)
    return p, slack(p)


def _orphans(w: _Wrapped) -> list[str]:
    out = []
    paras = [w.summary] + [b for r in w.roles for b in r] + [b for pr in w.projects for b in pr]
    for lines in paras:
        if len(lines) > 1 and len(lines[-1].split()) <= ORPHAN_MAX_WORDS:
            out.append(" ".join(lines)[:70] + "…  → last line: " + repr(lines[-1]))
    return out


def _draw(doc: ResumeDoc, ops: list[tuple]) -> bytes:
    buf = io.BytesIO()
    c = Canvas(buf, pagesize=LETTER, invariant=True, pageCompression=1)
    c.setTitle(doc.title_meta)
    c.setAuthor(doc.name)
    c.setCreator("JobPilot")
    c.setLineWidth(0.6)
    for op in ops:
        kind = op[0]
        if kind == "text":
            _, x, y, f, sz, t = op
            c.setFont(f, sz)
            c.drawString(x, y, t)
        elif kind == "ctext":
            _, x, y, f, sz, t = op
            c.setFont(f, sz)
            c.drawCentredString(x, y, t)
        elif kind == "rtext":
            _, x, y, f, sz, t = op
            c.setFont(f, sz)
            c.drawRightString(x, y, t)
        elif kind == "runs":
            _, x, y, runs = op
            for f, sz, t in runs:
                c.setFont(f, sz)
                c.drawString(x, y, t)
                x += width(t, f, sz)
        elif kind == "dot":
            _, x, y, r = op
            c.circle(x, y, r, stroke=0, fill=1)
        elif kind == "rule":
            _, x1, x2, y = op
            c.line(x1, y, x2, y)
    c.showPage()
    c.save()
    return buf.getvalue()


def render(doc: ResumeDoc) -> RenderResult:
    _register_fonts()
    best: tuple[Params, float, _Wrapped] | None = None
    for size in FONT_STEPS:
        w = _wrap_all(doc, size)
        params, slack = _fit(doc, w, size)
        best = (params, slack, w)
        if slack >= 0:
            break
    params, slack, w = best
    ops, y = _layout(doc, w, params)
    n_lines = sum(1 for o in ops if o[0] in ("text", "runs"))
    res = RenderResult(ok=False, pdf=None, params=params, fill=_fill(y, params.size), lines=n_lines)
    res.orphans = _orphans(w)
    s = params.size
    for label, items in doc.skills:
        if width(f"{label}: ", BOLD, s) + width(items, REG, s) > TEXT_W:
            res.long_skill_lines.append(label)
    for r in doc.roles:
        head = width(r.employer, BOLD, s) + width(SEP, REG, s) + width(r.title, ITAL, s)
        if head + width(r.dates, REG, s) + 12 > TEXT_W:
            res.problems.append(f"{r.employer}: title line collides with dates")
    if slack < 0:
        res.overflow_pt = -slack
        res.problems.append(f"does not fit on one page even at {s}pt with tight spacing: "
                            f"cut about {int(-slack // params.lead) + 1} lines")
    elif res.fill < MIN_FILL:
        res.underfill_pt = (MIN_FILL - res.fill) * (PAGE_H - TOP - BOTTOM)
        res.problems.append(f"page is only {res.fill:.0%} full at maximum spacing: "
                            f"add about {int(res.underfill_pt // params.lead) + 1} lines of content")
    long = [" ".join(lines)[:60] for r in w.roles for lines in r if len(lines) > MAX_BULLET_LINES]
    if long:
        res.problems.append(f"bullets longer than {MAX_BULLET_LINES} lines: " + "; ".join(long))
    if res.orphans:
        res.problems.append(f"{len(res.orphans)} paragraph(s) end with a one- or two-word line")
    if res.long_skill_lines:
        res.problems.append("skill lines wider than one line: " + ", ".join(res.long_skill_lines))
    if slack >= 0:
        res.pdf = _draw(doc, ops)
    res.ok = not res.problems and res.pdf is not None
    return res
