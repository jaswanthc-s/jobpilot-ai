"""Deterministic job filters. No AI.

Each rule returns reasons with the exact text that triggered it, so a
filtered job can be explained and overridden. When the text is ambiguous the
rule keeps the job and records a flag instead of guessing.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# ---------------------------------------------------------------- location

US_STATES = {
    "AL": "alabama", "AK": "alaska", "AZ": "arizona", "AR": "arkansas", "CA": "california", "CO": "colorado",
    "CT": "connecticut", "DE": "delaware", "FL": "florida", "GA": "georgia", "HI": "hawaii", "ID": "idaho",
    "IL": "illinois", "IN": "indiana", "IA": "iowa", "KS": "kansas", "KY": "kentucky", "LA": "louisiana",
    "ME": "maine", "MD": "maryland", "MA": "massachusetts", "MI": "michigan", "MN": "minnesota",
    "MS": "mississippi", "MO": "missouri", "MT": "montana", "NE": "nebraska", "NV": "nevada",
    "NH": "new hampshire", "NJ": "new jersey", "NM": "new mexico", "NY": "new york", "NC": "north carolina",
    "ND": "north dakota", "OH": "ohio", "OK": "oklahoma", "OR": "oregon", "PA": "pennsylvania",
    "RI": "rhode island", "SC": "south carolina", "SD": "south dakota", "TN": "tennessee", "TX": "texas",
    "UT": "utah", "VT": "vermont", "VA": "virginia", "WA": "washington", "WV": "west virginia",
    "WI": "wisconsin", "WY": "wyoming", "DC": "district of columbia",
}
US_CITIES = {
    "san francisco", "new york", "nyc", "seattle", "austin", "dallas", "houston", "boston", "chicago",
    "los angeles", "palo alto", "mountain view", "menlo park", "sunnyvale", "san jose", "san mateo",
    "redwood city", "denver", "atlanta", "washington dc", "irving", "plano", "richardson", "frisco",
    "san diego", "pittsburgh", "philadelphia", "miami", "salt lake city", "bellevue", "redmond",
    "cambridge, ma", "sf bay area", "bay area", "brooklyn", "arlington, va", "reston", "raleigh",
}
US_MARKERS = re.compile(r"\b(united states|u\.s\.a?\.?|usa|us-remote|remote[\s,(-]*(us|u\.s\.|usa|united states))\b", re.I)
NON_US = re.compile(
    r"\b(canada|toronto|vancouver|montreal|london|uk|united kingdom|ireland|dublin|india|bangalore|bengaluru|"
    r"hyderabad|pune|mumbai|singapore|australia|sydney|melbourne|germany|berlin|munich|france|paris|"
    r"netherlands|amsterdam|spain|madrid|barcelona|poland|warsaw|israel|tel aviv|japan|tokyo|korea|seoul|"
    r"china|beijing|shanghai|brazil|sao paulo|mexico|argentina|switzerland|zurich|sweden|stockholm|"
    r"denmark|copenhagen|emea|apac|latam|europe|philippines|vietnam|taiwan|new zealand|portugal|lisbon|"
    r"italy|milan|romania|ukraine|czech|prague|hong kong|uae|dubai|saudi|south africa|nigeria|kenya|"
    r"colombia|chile|costa rica)\b", re.I)
DFW = {"dallas", "irving", "plano", "richardson", "frisco", "fort worth", "arlington, tx", "addison",
       "lewisville", "carrollton", "coppell", "las colinas", "mckinney", "allen", "grapevine"}


def location_tier(location: str | None, arrangement: str | None = None) -> tuple[int, str]:
    """1 DFW, 2 other Texas, 3 remote US, 4 other US, 5 unknown, 9 outside US."""
    loc = (location or "").lower()
    parts = re.split(r"[;|/]| or ", loc) if loc else []
    tiers = [_one_location(p.strip(), arrangement) for p in parts if p.strip()] or [_one_location("", arrangement)]
    return min(tiers)


def _one_location(loc: str, arrangement: str | None) -> tuple[int, str]:
    if not loc:
        return (3, "remote (country not stated)") if arrangement == "remote" else (5, "location unknown")
    if any(c in loc for c in DFW):
        return 1, "DFW"
    if re.search(r"\b(tx|texas)\b", loc):
        return 2, "Texas"
    is_us = bool(US_MARKERS.search(loc)) or any(c in loc for c in US_CITIES) or bool(
        re.search(r",\s*(" + "|".join(US_STATES) + r")\b", loc, re.I)) or any(
        re.search(rf"\b{name}\b", loc) for name in US_STATES.values() if name not in ("washington", "georgia"))
    remote = "remote" in loc or arrangement == "remote"
    if is_us:
        return (3, "remote US") if remote else (4, "US")
    if NON_US.search(loc):
        return 9, "outside US"
    if remote:
        return 3, "remote (country not stated)"
    return 5, "location unknown"


# ---------------------------------------------------------------- role

AI_TITLE = re.compile(
    r"\b(ai|a\.i\.|ml|machine learning|llm|llms|genai|gen ai|generative|deep learning|nlp|agentic|agents?|"
    r"forward[- ]deployed|deployment strategist|applied (ai|ml|scientist)|mlops|ml ops|inference|"
    r"model|models|rag|conversational|intelligence)\b", re.I)
ENGINEERING_TITLE = re.compile(r"\b(engineer|engineering|developer|architect|member of technical staff|mts|scientist)\b", re.I)
EXCLUDED_TITLE = re.compile(
    r"\b(manager|director|head of|vp|vice president|chief|team lead|tech lead|technical lead|lead\b(?! to)|"
    r"recruit\w*|sales|account executive|marketing|counsel|attorney|designer|intern|internship|"
    r"principal)\b", re.I)
GENERIC_SWE = re.compile(r"\b(software|backend|back end|full[- ]?stack|platform|infrastructure|data)\b.*\b(engineer|developer)\b", re.I)
AI_DESC_TERMS = re.compile(r"\b(llm|large language model|generative ai|genai|rag|retrieval|embedding|fine-tun|"
                           r"machine learning|pytorch|langchain|agentic|ai agents?|prompt)\w*", re.I)


def role_check(title: str, description: str, excluded_terms: list[str] | None = None) -> tuple[bool, str]:
    t = title.lower()
    for term in excluded_terms or []:
        if term.strip() and term.strip().lower() in t:
            return False, f"excluded title term '{term.strip()}'"
    m = EXCLUDED_TITLE.search(title)
    if m:
        return False, f"excluded title term '{m.group(0)}'"
    if not ENGINEERING_TITLE.search(title):
        return False, "not an engineering title"
    if AI_TITLE.search(title):
        return True, "AI/ML title"
    if GENERIC_SWE.search(title):
        found = [m.group(0).lower() for m in AI_DESC_TERMS.finditer(description or "")]
        hits, distinct = len(found), len(set(found))
        if hits >= 8 and distinct >= 4:
            return True, f"software role with substantial AI/ML work ({hits} AI terms, {distinct} distinct)"
        return False, "software role without substantial AI/ML responsibilities"
    return False, "title not in target roles"


# ---------------------------------------------------------------- eligibility

_NEG = r"(not|no|isn't|is not|n't|without)\b[^.]{0,25}"
CITIZENSHIP = [
    re.compile(r"\b(must|required to|need to)\s+be\s+(a\s+)?u\.?s\.?\s+citizens?\b", re.I),
    re.compile(r"\bu\.?s\.?\s+citizens?(hip)?\s+(is\s+|are\s+)?(required|only|mandatory)\b", re.I),
    re.compile(r"\bonly\s+u\.?s\.?\s+citizens\b", re.I),
    re.compile(r"\b(citizens?|citizenship)\s+(is\s+)?required\b", re.I),
]
GREEN_CARD_ONLY = [
    re.compile(r"\b(green card|permanent residents?|gc)\s+(holders?\s+)?only\b", re.I),
    re.compile(r"\b(usc|u\.s\. citizens?)\s*(/|or|and)\s*(gc|green card|permanent residents?)\s+(holders?\s+)?(only|required)\b", re.I),
]
H1B_ONLY = [re.compile(r"\bh-?1b\s+(holders?|candidates?)\s+only\b", re.I)]
CLEARANCE = [
    re.compile(r"\b(active|current)\s+(secret|top secret|ts|ts/sci)\b[^.]{0,30}clearance", re.I),
    re.compile(r"\b(security\s+)?clearance\s+(is\s+)?required\b", re.I),
    re.compile(r"\bmust\s+(be able to\s+)?(obtain|hold|maintain|possess)\b[^.]{0,40}\bclearance\b", re.I),
    re.compile(r"\bts/sci\b", re.I),
    re.compile(r"\bitar\b[^.]{0,80}\b(u\.?s\.? persons?|citizens?)\b", re.I),
    re.compile(r"\b(u\.?s\.? persons?)\b[^.]{0,60}\b(itar|export control)", re.I),
]
OPT_EXCLUDED = [
    re.compile(r"\b(not|unable to|cannot|can't|won't|will not)\s+(accept|consider|support|hire)\b[^.]{0,40}\b(opt|cpt|f-?1|stem opt)\b", re.I),
    re.compile(r"\b(opt|cpt|f-?1)\b[^.]{0,30}\b(not (accepted|eligible|considered|supported))\b", re.I),
    re.compile(r"\bno\s+(opt|cpt)\b", re.I),
]
OPT_ACCEPTED = [
    re.compile(r"\b(accept|consider|welcome|open to|support)\w*\b[^.]{0,40}\b(stem opt|opt|f-?1)\b", re.I),
    re.compile(r"\b(stem opt|opt)\b[^.]{0,30}\b(accepted|welcome|eligible|candidates are encouraged)\b", re.I),
]
NO_SPONSORSHIP = [
    re.compile(r"\b(not|unable to|cannot|can't|won't|will not|does not|do not)\s+(provide\s+|offer\s+)?sponsor", re.I),
    re.compile(r"\bsponsorship\b[^.]{0,30}\b(not|unavailable|is not)\b", re.I),
    re.compile(r"\bwithout\s+(the\s+)?need\s+for\s+(current\s+or\s+future\s+)?(visa\s+)?sponsorship\b", re.I),
]
EVERIFY = re.compile(r"\be-?verify\b", re.I)


def _negated(text: str, start: int) -> bool:
    window = text[max(0, start - 40):start].lower()
    return bool(re.search(r"\b(not|no|isn't|is not|without|neither)\b[^.]*$", window))


def _first(patterns, text: str, check_negation: bool = True):
    for p in patterns:
        for m in p.finditer(text):
            if check_negation and _negated(text, m.start()):
                continue
            return m
    return None


def _quote(text: str, m) -> str:
    s, e = max(0, m.start() - 60), min(len(text), m.end() + 60)
    return re.sub(r"\s+", " ", text[s:e]).strip()


# ---------------------------------------------------------------- experience

_YEARS = re.compile(r"(\d{1,2})(?:\.\d)?\s*(?:\+|plus)?\s*(?:-|–|to)?\s*(\d{1,2})?\s*\+?\s*(?:years?|yrs?)\b", re.I)
_PREFERRED = re.compile(r"\b(prefer\w*|nice[- ]to[- ]have|bonus|ideal\w*|plus\b|desired|a plus|advantage)", re.I)
_PREF_HEADER = re.compile(r"(preferred|nice to have|bonus|good to have|plus)[^\n]{0,30}(qualifications|skills|experience|points)?\s*:?\s*$", re.I)
_REQ_HEADER = re.compile(r"(required|minimum|basic|must[- ]have|what you('ll)? (need|bring)|requirements|qualifications|"
                         r"(you|you'll) (might|will)? ?thrive|what we look for|who you are|about you)[^\n]{0,40}:?\s*$", re.I)
_NOT_EXPERIENCE = re.compile(r"\b(company|founded|history|old|age|warranty|in business|anniversary|decades?)\b", re.I)


def experience_years(description: str) -> tuple[float | None, float | None, list[str]]:
    """Returns (required_min, preferred_min, evidence). Required = the largest
    minimum among requirement statements; ranges count by their lower bound."""
    required: list[float] = []
    preferred: list[float] = []
    evidence: list[str] = []
    section = "unknown"
    for raw_line in (description or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if len(line) < 60 and _PREF_HEADER.search(line):
            section = "preferred"
            continue
        if len(line) < 60 and _REQ_HEADER.search(line):
            section = "required"
            continue
        for sentence in re.split(r"(?<=[.;])\s+", line):
            for m in _YEARS.finditer(sentence):
                low = float(m.group(1))
                if low == 0 or low > 20:
                    continue
                ctx = sentence[max(0, m.start() - 40): m.end() + 60]
                if _NOT_EXPERIENCE.search(ctx) or not re.search(r"experience|exp\b|working|building|developing|industry|professional|engineering|software|ml|ai\b|"
                                                                                r"data|scien|quantitative|analytic|research|statistic|role\b", ctx, re.I):
                    continue
                is_pref = section == "preferred" or bool(_PREFERRED.search(sentence))
                (preferred if is_pref else required).append(low)
                evidence.append(("preferred: " if is_pref else "required: ") + sentence.strip()[:200])
    return (max(required) if required else None, max(preferred) if preferred else None, evidence)


# ---------------------------------------------------------------- result

@dataclass
class FilterResult:
    qualified: bool
    reasons: list[str] = field(default_factory=list)      # why rejected
    flags: list[str] = field(default_factory=list)        # kept, but needs attention
    opt_status: str = "unknown"
    everify_status: str = "unknown"
    location_tier: int = 5
    location_label: str = "location unknown"
    required_years: float | None = None
    preferred_years: float | None = None
    evidence: list[dict] = field(default_factory=list)


def evaluate(title: str, description: str, location: str | None, arrangement: str | None,
             *, max_required_years: float = 5, excluded_terms: list[str] | None = None,
             known_required_years: float | None = None) -> FilterResult:
    r = FilterResult(qualified=True)
    text = description or ""

    ok, why = role_check(title, text, excluded_terms)
    if not ok:
        r.reasons.append(why)

    r.location_tier, r.location_label = location_tier(location, arrangement)
    if r.location_tier == 9:
        r.reasons.append(f"outside US ({location})")

    for topic, patterns, label in (
        ("citizenship", CITIZENSHIP, "requires US citizenship"),
        ("citizenship", GREEN_CARD_ONLY, "citizens or green card holders only"),
        ("other", H1B_ONLY, "H-1B holders only"),
        ("clearance", CLEARANCE, "requires security clearance / US person"),
        ("opt", OPT_EXCLUDED, "explicitly excludes OPT"),
    ):
        m = _first(patterns, text)
        if m:
            r.reasons.append(label)
            r.evidence.append({"topic": topic, "finding": label, "quote": _quote(text, m), "explicit": True})
            if topic == "opt":
                r.opt_status = "excluded"

    if r.opt_status != "excluded":
        m = _first(OPT_ACCEPTED, text)
        if m:
            r.opt_status = "accepted"
            r.evidence.append({"topic": "opt", "finding": "OPT accepted", "quote": _quote(text, m), "explicit": True})
    m = _first(NO_SPONSORSHIP, text, check_negation=False)
    if m:
        r.flags.append("no future sponsorship: confirm current STEM OPT employment is accepted")
        r.evidence.append({"topic": "sponsorship", "finding": "no sponsorship", "quote": _quote(text, m), "explicit": True})
    m = EVERIFY.search(text)
    if m:
        r.everify_status = "yes"
        r.evidence.append({"topic": "everify", "finding": "mentions E-Verify", "quote": _quote(text, m), "explicit": True})

    req, pref, ev = experience_years(text)
    if known_required_years is not None:
        req = known_required_years
    r.required_years, r.preferred_years = req, pref
    if req is not None and req > max_required_years:
        r.reasons.append(f"requires {req:g}+ years (max {max_required_years:g})")
        r.evidence.append({"topic": "other", "finding": "experience", "quote": "; ".join(e for e in ev if e.startswith("required"))[:400], "explicit": True})
    if req is None and ev == []:
        r.flags.append("experience requirement not stated")

    r.qualified = not r.reasons
    return r
