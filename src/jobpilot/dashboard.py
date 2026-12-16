"""Local dashboard (localhost only). Starlette + Jinja2, server-rendered, no JavaScript build.

Run: `jobpilot dashboard` then open http://127.0.0.1:8765
"""
from __future__ import annotations

import json
import threading
from urllib.parse import quote

from jinja2 import DictLoader, Environment, select_autoescape
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, RedirectResponse
from starlette.routing import Route

from . import store
from .config import ROOT, Settings, load_settings
from .db import connect
from .intake import LINKEDIN_SEARCHES
from .states import Status
from .util import now

FLAG_KEYS = ("paused", "dry_run", "submission_enabled")

BASE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>JobPilot · {{ title }}</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
:root{--fg:#1d1d1f;--mut:#6e6e73;--line:#e5e5ea;--bg:#fbfbfd;--acc:#0a66c2;--bad:#b42318;--ok:#067647}
body{font:14px/1.45 system-ui,-apple-system,Segoe UI,sans-serif;color:var(--fg);background:var(--bg);margin:0}
header{display:flex;gap:18px;align-items:center;padding:10px 24px;border-bottom:1px solid var(--line);background:#fff}
header b{font-size:16px;margin-right:12px} header a{color:var(--fg);text-decoration:none} header a.on{color:var(--acc);font-weight:600}
main{padding:20px 24px;max-width:1200px} h1{font-size:20px;margin:0 0 14px} h2{font-size:15px;margin:22px 0 8px}
table{border-collapse:collapse;width:100%;background:#fff} th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--mut);font-weight:500;font-size:12px} .mut{color:var(--mut)} .tiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px}
.tile{background:#fff;border:1px solid var(--line);border-radius:8px;padding:10px 12px}.tile .n{font-size:22px;font-weight:600}.tile .l{color:var(--mut);font-size:12px}
.pill{display:inline-block;padding:1px 8px;border-radius:10px;font-size:12px;background:#eef}.bad{color:var(--bad)}.ok{color:var(--ok)}
pre{white-space:pre-wrap;background:#fff;border:1px solid var(--line);padding:12px;border-radius:8px;max-height:480px;overflow:auto}
input,select,textarea,button{font:inherit} input[type=text],input[type=search],textarea{padding:5px 8px;border:1px solid var(--line);border-radius:6px}
button{padding:5px 12px;border:1px solid var(--acc);background:var(--acc);color:#fff;border-radius:6px;cursor:pointer} button.sec{background:#fff;color:var(--acc)}
.banner{padding:8px 12px;border-radius:8px;margin-bottom:14px;background:#fff4e5;border:1px solid #f5c26b}
</style></head><body>
<header><b>JobPilot</b>
{% for href,label in nav %}<a href="{{ href }}" class="{{ 'on' if href==active else '' }}">{{ label }}</a>{% endfor %}
<span class="mut" style="margin-left:auto">{{ 'PAUSED · ' if flags.paused else '' }}{{ 'dry run · ' if flags.dry_run else '' }}submission {{ 'ON' if flags.submission_enabled and not flags.dry_run and not flags.paused else 'off' }}</span>
</header><main>{% if msg %}<div class="banner">{{ msg }}</div>{% endif %}{% block body %}{% endblock %}</main></body></html>"""

OVERVIEW = """{% extends "base" %}{% block body %}<h1>Overview</h1>
<div class="tiles">{% for label,n in tiles %}<div class="tile"><div class="n">{{ n }}</div><div class="l">{{ label }}</div></div>{% endfor %}</div>
<p class="mut">Last discovery run: {{ last_run or 'never' }}. Times are UTC.</p>
<form method="post" action="/run" style="display:inline"><button>Run discovery now</button></form>
<span class="mut">&nbsp;Runs in the background; refresh in a minute.</span>
<h2>Source health</h2><table><tr><th>Source</th><th>Last run</th><th>Last outcome</th><th>OK</th><th>Failed</th><th>Restricted</th><th>New jobs</th><th>Last error</th></tr>
{% for s in sources %}<tr><td>{{ s.source }}</td><td class="mut">{{ s.last_run }}</td>
<td class="{{ 'ok' if s.last_outcome=='ok' else 'bad' }}">{{ s.last_outcome }}</td><td>{{ s.ok_runs }}</td><td>{{ s.failed_runs }}</td><td>{{ s.restricted_runs }}</td><td>{{ s.new_jobs }}</td><td class="mut">{{ s.last_error or '' }}</td></tr>{% endfor %}</table>
<h2>LinkedIn searches</h2><p>{% for u in linkedin %}<a href="{{ u }}" target="_blank" rel="noopener">Search {{ loop.index }}</a>{{ ' · ' if not loop.last }}{% endfor %}
<span class="mut"> (open in your browser, then add jobs on the Add job page)</span></p>
{% endblock %}"""

QUEUE = """{% extends "base" %}{% block body %}<h1>Jobs</h1>
<form method="get"><input type="search" name="q" value="{{ q }}" placeholder="Job ID, requisition, company or role" size="40">
<select name="status"><option value="">Qualified and active</option>{% for s in statuses %}<option {{ 'selected' if s==status }}>{{ s }}</option>{% endfor %}<option value="ALL" {{ 'selected' if status=='ALL' }}>All</option></select>
<button>Search</button></form><p class="mut">{{ rows|length }} shown{{ ' (first 300)' if rows|length==300 }}. Ranked best first.</p>
<table><tr><th>Job</th><th>Company</th><th>Role</th><th>Location</th><th>Status</th><th>Why this rank</th></tr>
{% for r in rows %}<tr><td><a href="/job/{{ r.id }}">{{ r.id }}</a></td><td>{{ r.company }}</td><td>{{ r.title }}</td><td class="mut">{{ r.location or '' }}</td>
<td><span class="pill">{{ r.status }}</span></td><td class="mut">{{ r.rank_explanation or '' }}</td></tr>{% endfor %}</table>{% endblock %}"""

JOB = """{% extends "base" %}{% block body %}<h1>{{ j.title }} · {{ j.company }}</h1>
<p><span class="pill">{{ j.status }}</span> &nbsp;{{ j.id }}{% if j.requisition_id %} · Req {{ j.requisition_id }}{% endif %} · {{ j.location or 'location unknown' }}</p>
<table><tr><th>Apply URL</th><td>{% if j.official_apply_url %}<a href="{{ j.official_apply_url }}" target="_blank" rel="noopener">{{ j.official_apply_url }}</a>{% else %}<span class="mut">unknown</span>{% endif %}</td></tr>
<tr><th>Posted</th><td>{{ j.posted_at or 'unknown' }} <span class="mut">(first seen {{ j.first_discovered_at }})</span></td></tr>
<tr><th>Experience</th><td>required {{ j.required_years_min if j.required_years_min is not none else 'not stated' }}; preferred {{ j.preferred_years_min if j.preferred_years_min is not none else 'not stated' }}</td></tr>
<tr><th>OPT / E-Verify / I-983</th><td>{{ j.opt_status }} / {{ j.everify_status }} / {{ j.i983_status }}</td></tr>
<tr><th>Rank</th><td>{{ j.rank_explanation or '' }}</td></tr>
<tr><th>Sources</th><td>{% for s in srcs %}{% if s.source_url %}<a href="{{ s.source_url }}" target="_blank" rel="noopener">{{ s.source }}</a>{% else %}{{ s.source }}{% endif %}{{ ', ' if not loop.last }}{% endfor %}</td></tr></table>
{% if allowed %}<form method="post" action="/job/{{ j.id }}/status" style="margin-top:10px">Move to
<select name="target">{% for t in allowed %}<option>{{ t }}</option>{% endfor %}</select>
<input type="text" name="evidence" placeholder="Reason / evidence" size="40"> <button class="sec">Update</button></form>{% endif %}
<h2>Eligibility evidence</h2>{% if ev %}<table><tr><th>Topic</th><th>Finding</th><th>Quote</th></tr>{% for e in ev %}<tr><td>{{ e.topic }}</td><td>{{ e.finding }}</td><td class="mut">{{ e.quote }}</td></tr>{% endfor %}</table>{% else %}<p class="mut">None found in the posting.</p>{% endif %}
<h2>Analysis</h2>{% if analysis %}<pre>{{ analysis }}</pre>{% else %}<p class="mut">Not analyzed yet.</p>{% endif %}
<h2>Resumes</h2>{% if resumes %}<table><tr><th>Version</th><th>Status</th><th>SHA-256</th><th>Created</th></tr>{% for r in resumes %}<tr><td><a href="/job/{{ j.id }}/resume/{{ r.version }}">v{{ r.version }} (PDF)</a></td><td>{{ r.status }}{% if r.status == 'approved' %} <form method="post" action="/job/{{ j.id }}/ready" style="display:inline"><button title="Copy to data\\upload and open File Explorer">Ready to upload</button></form>{% endif %}</td><td class="mut">{{ r.sha256[:16] }}…</td><td class="mut">{{ r.created_at }}</td></tr>{% endfor %}</table>{% else %}<p class="mut">None yet.</p>{% endif %}
<h2>Applications</h2>{% if apps %}<table><tr><th>Attempt</th><th>Status</th><th>Submitted</th><th>Confirmation</th></tr>{% for a in apps %}<tr><td>{{ a.attempt }}</td><td>{{ a.status }}</td><td>{{ a.submitted_at or '' }}</td><td class="mut">{{ a.confirmation_json or '' }}</td></tr>{% endfor %}</table>{% else %}<p class="mut">None yet.</p>{% endif %}
<h2>Original description</h2><pre>{{ j.description }}</pre>
<h2>History</h2><table><tr><th>When (UTC)</th><th>Change</th><th>By</th><th>Detail</th></tr>{% for e in events %}<tr><td class="mut">{{ e.at }}</td><td>{{ (e.from_status or '') ~ ' → ' ~ e.to_status if e.to_status else e.kind }}</td><td class="mut">{{ e.actor }}</td><td>{{ e.detail or '' }}</td></tr>{% endfor %}</table>
{% endblock %}"""

INPUT = """{% extends "base" %}{% block body %}<h1>Input Center</h1>
<p class="mut">Things only you can resolve. Resolving one doesn't restart anything else.</p>
{% if not blockers %}<p>Nothing needs you right now.</p>{% endif %}
{% for b in blockers %}<div class="tile" style="margin-bottom:10px"><b>{{ b.kind }}</b>{% if b.job_id %} · <a href="/job/{{ b.job_id }}">{{ b.job_id }}</a>{% endif %} <span class="mut">{{ b.created_at }}</span>
<p>{{ b.message }}</p>{% if b.context_json %}<pre>{{ b.context_json }}</pre>{% endif %}
<form method="post" action="/blocker/{{ b.id }}"><input type="text" name="resolution" placeholder="Your answer or resolution" size="60" required> <button>Resolve</button></form></div>{% endfor %}
<h2>Profile gaps</h2>{% if gaps %}<ul>{% for g in gaps %}<li>{{ g }}</li>{% endfor %}</ul>{% else %}<p class="mut">None.</p>{% endif %}
{% endblock %}"""

ADD = """{% extends "base" %}{% block body %}<h1>Add a LinkedIn job</h1>
<p class="mut">Paste the link and the description from LinkedIn. JobPilot never opens LinkedIn itself.</p>
<form method="post" action="/add"><table>
<tr><th>LinkedIn job link</th><td><input type="text" name="url" size="80" required></td></tr>
<tr><th>Company</th><td><input type="text" name="company" required></td></tr>
<tr><th>Job title</th><td><input type="text" name="title" size="60" required></td></tr>
<tr><th>Location</th><td><input type="text" name="location"></td></tr>
<tr><th>Official apply URL</th><td><input type="text" name="apply_url" size="80" placeholder="if the job redirects to the employer"></td></tr>
<tr><th>Applicants shown</th><td><input type="text" name="applicants" size="6" placeholder="leave blank if unknown"></td></tr>
<tr><th>Easy Apply?</th><td><input type="checkbox" name="easy_apply" value="1"></td></tr>
<tr><th>Description</th><td><textarea name="description" rows="14" cols="90" required></textarea></td></tr></table>
<p><button>Add job</button></p></form>{% endblock %}"""

SETTINGS = """{% extends "base" %}{% block body %}<h1>Settings</h1>
<h2>Controls</h2><form method="post" action="/flags"><table>
{% for k,label in flag_labels %}<tr><th>{{ label }}</th><td><select name="{{ k }}"><option value="1" {{ 'selected' if flags[k] }}>on</option><option value="0" {{ 'selected' if not flags[k] }}>off</option></select></td></tr>{% endfor %}
</table><p><button>Save controls</button> <span class="mut">Submission happens only when it is on, dry run is off, nothing is paused, and the portal workflow is approved.</span></p></form>
<h2>Configuration</h2><p class="mut">Edit <code>config\\settings.toml</code>, <code>config\\sources.toml</code> and <code>config\\model_routing.toml</code>; changes apply on the next run.</p>
<pre>{{ settings_json }}</pre>{% endblock %}"""

NAV = [("/", "Overview"), ("/jobs", "Jobs"), ("/input", "Input Center"), ("/add", "Add job"), ("/settings", "Settings")]


def flags(conn, settings: Settings) -> dict:
    out = {"paused": settings.run.paused, "dry_run": settings.run.dry_run,
           "submission_enabled": settings.run.submission_enabled}
    for k, v in conn.execute("SELECT key, value FROM settings_kv WHERE key IN ('paused','dry_run','submission_enabled')"):
        out[k] = v == "1"
    return out


def effective_settings(conn, settings: Settings) -> Settings:
    s = settings.model_copy(deep=True)
    for k, v in flags(conn, settings).items():
        setattr(s.run, k, v)
    return s


def create_app(settings: Settings | None = None, sources_path=None) -> Starlette:
    settings = settings or load_settings()
    sources_path = sources_path or ROOT / "config" / "sources.toml"
    env = Environment(loader=DictLoader({"base": BASE, "overview": OVERVIEW, "queue": QUEUE, "job": JOB,
                                         "input": INPUT, "add": ADD, "settings": SETTINGS}),
                      autoescape=select_autoescape(default=True, default_for_string=True))

    def db():
        return connect(settings.db_path)

    def render(name, request, conn, **ctx):
        ctx.update(nav=NAV, active=request.url.path if request.url.path != "" else "/",
                   flags=flags(conn, settings), msg=request.query_params.get("msg"), title=name)
        return HTMLResponse(env.get_template(name).render(**ctx))

    async def overview(request: Request):
        conn = db()
        today = now().strftime("%Y-%m-%d")
        c = lambda sql, *a: conn.execute(sql, a).fetchone()[0]
        tiles = [
            ("Discovered today", c("SELECT COUNT(*) FROM jobs WHERE first_discovered_at >= ?", today)),
            ("Qualified (open)", c("SELECT COUNT(*) FROM jobs WHERE status='QUALIFIED'")),
            ("Filtered out", c("SELECT COUNT(*) FROM jobs WHERE status='FILTERED_OUT'")),
            ("Duplicates merged", c("SELECT COUNT(*) FROM job_sources") - c("SELECT COUNT(*) FROM jobs")),
            ("Resumes generated", c("SELECT COUNT(*) FROM resume_versions")),
            ("Resumes approved", c("SELECT COUNT(*) FROM resume_versions WHERE status='approved'")),
            ("Applied", c("SELECT COUNT(*) FROM jobs WHERE status IN ('APPLIED','INTERVIEW','OFFER','REJECTED')")),
            ("Pending", c("SELECT COUNT(*) FROM jobs WHERE status IN ('READY_TO_APPLY','APPLYING','NEEDS_INPUT','NEEDS_VERIFICATION','NEEDS_APPROVAL','ELIGIBILITY_REVIEW','SUBMISSION_UNCONFIRMED')")),
            ("Blocked", c("SELECT COUNT(*) FROM jobs WHERE status='BLOCKED'")),
            ("Failed", c("SELECT COUNT(*) FROM jobs WHERE status='FAILED'")),
            ("Interviews", c("SELECT COUNT(*) FROM jobs WHERE status='INTERVIEW'")),
            ("Open blockers", c("SELECT COUNT(*) FROM blockers WHERE status='open'")),
        ]
        sources = conn.execute(
            "SELECT source, MAX(started_at) last_run, SUM(outcome='ok') ok_runs, SUM(outcome='failed') failed_runs, "
            "SUM(outcome='restricted') restricted_runs, SUM(new_jobs) new_jobs, "
            "(SELECT outcome FROM source_runs r2 WHERE r2.source=r.source ORDER BY id DESC LIMIT 1) last_outcome, "
            "(SELECT error FROM source_runs r3 WHERE r3.source=r.source ORDER BY id DESC LIMIT 1) last_error "
            "FROM source_runs r GROUP BY source ORDER BY (last_outcome='ok'), source").fetchall()
        last = conn.execute("SELECT MAX(finished_at) FROM source_runs WHERE outcome='ok'").fetchone()[0]
        return render("overview", request, conn, tiles=tiles, sources=sources, last_run=last, linkedin=LINKEDIN_SEARCHES)

    async def jobs(request: Request):
        conn = db()
        q = request.query_params.get("q", "").strip()
        status = request.query_params.get("status", "")
        sql, args = "SELECT id, company, title, location, status, rank_explanation FROM jobs WHERE 1=1", []
        if status and status != "ALL":
            sql += " AND status = ?"
            args.append(status)
        elif not status:
            sql += " AND status NOT IN ('FILTERED_OUT','SKIPPED','REJECTED')"
        if q:
            like = f"%{q}%"
            sql += " AND (id LIKE ? OR requisition_id LIKE ? OR company LIKE ? OR title LIKE ?)"
            args += [like] * 4
        sql += " ORDER BY rank_key IS NULL, rank_key, first_discovered_at DESC LIMIT 300"
        rows = conn.execute(sql, args).fetchall()
        return render("queue", request, conn, rows=rows, q=q, status=status, statuses=[s.value for s in Status])

    async def job(request: Request):
        conn = db()
        jid = request.path_params["job_id"]
        j = store.get_job(conn, jid)
        if j is None:
            return HTMLResponse("Not found", status_code=404)
        from .states import TRANSITIONS
        a = conn.execute("SELECT analysis_json FROM job_analyses WHERE job_id=? ORDER BY id DESC LIMIT 1", (jid,)).fetchone()
        return render("job", request, conn, j=j,
                      srcs=conn.execute("SELECT * FROM job_sources WHERE job_id=?", (jid,)).fetchall(),
                      ev=conn.execute("SELECT * FROM eligibility_evidence WHERE job_id=?", (jid,)).fetchall(),
                      analysis=json.dumps(json.loads(a[0]), indent=2) if a else None,
                      resumes=conn.execute("SELECT * FROM resume_versions WHERE job_id=? ORDER BY version", (jid,)).fetchall(),
                      apps=conn.execute("SELECT * FROM applications WHERE job_id=? ORDER BY attempt", (jid,)).fetchall(),
                      events=conn.execute("SELECT * FROM job_events WHERE job_id=? ORDER BY id", (jid,)).fetchall(),
                      allowed=sorted(t.value for t in TRANSITIONS[Status(j["status"])]
                                     if t in (Status.QUALIFIED, Status.SKIPPED, Status.FILTERED_OUT, Status.INTERVIEW,
                                              Status.OFFER, Status.REJECTED, Status.ELIGIBILITY_REVIEW)))

    async def resume_pdf(request: Request):
        """Open a stored resume version. Served only if it sits in this job's folder and still
        matches its recorded checksum; the approved one is served under its upload file name."""
        from pathlib import Path
        from .artifacts import _manifest
        from .util import sha256_file
        conn = db()
        jid, ver = request.path_params["job_id"], request.path_params["version"]
        row = conn.execute("SELECT * FROM resume_versions WHERE job_id=? AND version=?", (jid, ver)).fetchone()
        if row is None:
            return HTMLResponse("Not found", status_code=404)
        data_dir = Path(settings.data_dir).resolve()
        path = (data_dir / row["pdf_path"]).resolve()
        if path.parent.parent != data_dir / "applications" or not path.parent.name.startswith(f"{jid}_"):
            return HTMLResponse("Resume file is outside this job's folder", status_code=409)
        if not path.exists() or sha256_file(path) != row["sha256"]:
            return HTMLResponse("Resume file is missing or changed since it was generated", status_code=409)
        name = path.name
        if row["status"] == "approved":
            name = _manifest(path.parent).get("upload_file", name)
        return FileResponse(path, media_type="application/pdf", filename=name,
                            content_disposition_type="inline")

    async def job_status(request: Request):
        conn = db()
        jid = request.path_params["job_id"]
        form = await request.form()
        try:
            store.transition(conn, jid, Status(form["target"]), actor="user", evidence=form.get("evidence") or None)
            msg = f"Moved to {form['target']}"
        except Exception as e:  # shown to you, nothing changed
            msg = f"Not changed: {e}"
        return RedirectResponse(f"/job/{jid}?msg={quote(msg)}", status_code=303)

    async def ready_upload(request: Request):
        from .artifacts import reveal, stage_for_upload
        conn = db()
        jid = request.path_params["job_id"]
        r = stage_for_upload(conn, settings.data_dir, jid)
        if r.ok:
            opened = reveal(r.path)
            msg = f"Ready: {r.path}" + (" (opened in File Explorer)" if opened else "")
        else:
            msg = "Not staged: " + "; ".join(r.problems)
        return RedirectResponse(f"/job/{jid}?msg={quote(msg)}", status_code=303)

    async def input_center(request: Request):
        conn = db()
        blockers = conn.execute("SELECT * FROM blockers WHERE status='open' ORDER BY created_at").fetchall()
        gaps = []
        path = settings.data_dir / "profile" / "master_profile.json"
        if path.exists():
            from .models import MasterProfile
            gaps = MasterProfile.model_validate_json(path.read_text("utf-8")).missing_for_applying()
        else:
            gaps = ["No master profile yet (data/profile/master_profile.json)"]
        return render("input", request, conn, blockers=blockers, gaps=gaps)

    async def resolve(request: Request):
        conn = db()
        form = await request.form()
        store.resolve_blocker(conn, int(request.path_params["bid"]), form["resolution"])
        return RedirectResponse("/input?msg=Resolved", status_code=303)

    async def add_form(request: Request):
        return render("add", request, db())

    async def add_submit(request: Request):
        from . import discovery
        from .intake import from_linkedin
        conn = db()
        f = await request.form()
        try:
            applicants = int(f["applicants"]) if f.get("applicants", "").strip() else None
            job = from_linkedin(f["url"], company=f["company"], title=f["title"], location=f.get("location") or None,
                                description=f["description"], official_apply_url=f.get("apply_url") or None,
                                applicant_count=applicants, easy_apply=bool(f.get("easy_apply")))
            jid, is_new, _ = discovery.ingest(conn, job, effective_settings(conn, settings), discovery.load_skills(settings))
        except Exception as e:
            return RedirectResponse(f"/add?msg={quote(f'Not added: {e}')}", status_code=303)
        note = "Added" if is_new else "Already known; linked as another source"
        return RedirectResponse(f"/job/{jid}?msg={quote(note)}", status_code=303)

    async def settings_page(request: Request):
        conn = db()
        labels = [("paused", "Pause everything"), ("dry_run", "Dry run (never submit)"), ("submission_enabled", "Submission enabled")]
        return render("settings", request, conn, flag_labels=labels,
                      settings_json=json.dumps(json.loads(settings.model_dump_json()), indent=2))

    async def save_flags(request: Request):
        conn = db()
        form = await request.form()
        for k in FLAG_KEYS:
            store.set_flag(conn, k, form.get(k) == "1")
        return RedirectResponse("/settings?msg=Saved", status_code=303)

    async def run_now(request: Request):
        from . import discovery
        from .sources import build_sources

        def work():
            c = db()
            discovery.run(c, effective_settings(c, settings), build_sources(sources_path))
        threading.Thread(target=work, daemon=True).start()
        return RedirectResponse("/?msg=Discovery started", status_code=303)

    return Starlette(routes=[
        Route("/", overview), Route("/jobs", jobs), Route("/job/{job_id}", job), Route("/job/{job_id}/resume/{version:int}", resume_pdf),
        Route("/job/{job_id}/status", job_status, methods=["POST"]),
        Route("/job/{job_id}/ready", ready_upload, methods=["POST"]), Route("/input", input_center),
        Route("/blocker/{bid:int}", resolve, methods=["POST"]), Route("/add", add_form),
        Route("/add", add_submit, methods=["POST"]), Route("/settings", settings_page),
        Route("/flags", save_flags, methods=["POST"]), Route("/run", run_now, methods=["POST"]),
    ])


def serve(port: int = 8765, open_browser: bool = True) -> None:
    import socket
    import time
    import webbrowser

    import uvicorn

    url = f"http://127.0.0.1:{port}"
    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1", port)) == 0:
            print(f"Port {port} is already in use. Is the dashboard already running? Try {url}", flush=True)
            return
    app = create_app()

    def opener():
        for _ in range(60):  # wait up to 30 s for the server to accept connections
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", port)) == 0:
                    print(f"Dashboard ready: {url}  (keep this window open; Ctrl+C to stop)", flush=True)
                    if open_browser:
                        webbrowser.open(url)
                    return
            time.sleep(0.5)
        print("Dashboard did not start within 30 seconds; see the messages above.", flush=True)

    threading.Thread(target=opener, daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")  # localhost only
