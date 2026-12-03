"""Self-contained HTML report (spec §19) and status summary (spec §18)."""

from __future__ import annotations

import collections
import difflib
import html
import json
import sqlite3
from pathlib import Path

from .store import connect


def _load(run_dir: Path):
    conn = connect(run_dir / "run.sqlite", readonly=True)
    run = dict(conn.execute("SELECT * FROM run").fetchone())
    meta = {r["key"]: json.loads(r["value"]) for r in conn.execute("SELECT * FROM run_meta")}
    progs = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM program ORDER BY iteration")}
    return conn, run, meta, progs


def status_text(run_dir: Path) -> str:
    run_dir = Path(run_dir)
    conn, run, meta, progs = _load(run_dir)
    counts = collections.Counter(p["status"] for p in progs.values())
    cost = conn.execute("SELECT COALESCE(SUM(cost_usd),0) FROM llm_call").fetchone()[0]
    best = progs.get(meta.get("best_id"))
    lines = [f"Run {run['id']}  status: {run['status']}  problem: {run['problem_name']}"]
    if best:
        sp = f"{best['speedup']:.3f}× vs Seed" if best["speedup"] is not None else "n/a"
        lines.append(f"Best: {best['id']}  fitness {best['fitness']:.6g}  speedup {sp}")
    started = sum(1 for p in progs.values() if p["status"] in ("evaluated", "failed", "evaluating")) - 1
    lines.append(f"Evaluations started: {max(started, 0)}   cost: ${cost:.4f}   elapsed: {meta.get('elapsed_s', 0):.0f} s")
    lines.append("Programs: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    rows = conn.execute(
        "SELECT m.island_id, MAX(p.fitness) AS best, COUNT(*) AS n FROM island_member m "
        "JOIN program p ON p.id = m.program_id WHERE p.status='evaluated' GROUP BY m.island_id ORDER BY m.island_id")
    for r in rows:
        lines.append(f"  Island {r['island_id']}: best fitness {r['best']:.6g}  members {r['n']}")
    conn.close()
    return "\n".join(lines)


def _esc(x) -> str:
    return html.escape(str(x)) if x is not None else ""


def _fmt(x, nd=4) -> str:
    if x is None:
        return "–"
    if isinstance(x, float):
        return f"{x:.{nd}g}"
    return str(x)


PALETTE = ["#2f6fdb", "#d9822b", "#2e9e6a", "#b545b5", "#c23b3b", "#6b6b6b", "#8a6d1f", "#1f8a8a"]


def _fitness_svg(points, islands_best, overall_best) -> str:
    W, H, L, R, T, B = 760, 300, 64, 16, 16, 36
    if not points:
        return "<p>No evaluated Programs.</p>"
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    x0, x1 = min(xs), max(max(xs), min(xs) + 1)
    y0, y1 = min(ys), max(ys)
    if y0 == y1:
        y0, y1 = y0 - 1, y1 + 1
    pad = (y1 - y0) * 0.05
    y0, y1 = y0 - pad, y1 + pad
    sx = lambda x: L + (x - x0) / (x1 - x0) * (W - L - R)
    sy = lambda y: T + (1 - (y - y0) / (y1 - y0)) * (H - T - B)
    out = [f'<svg viewBox="0 0 {W} {H}" class="chart" role="img" aria-label="Fitness over evaluations">']
    for k in range(5):
        yv = y0 + (y1 - y0) * k / 4
        out.append(f'<line x1="{L}" x2="{W - R}" y1="{sy(yv):.1f}" y2="{sy(yv):.1f}" class="grid"/>'
                   f'<text x="{L - 6}" y="{sy(yv) + 4:.1f}" class="tick" text-anchor="end">{yv:.4g}</text>')
    for k in range(6):
        xv = x0 + (x1 - x0) * k / 5
        out.append(f'<text x="{sx(xv):.1f}" y="{H - 14}" class="tick" text-anchor="middle">{xv:.0f}</text>')
    out.append(f'<text x="{(L + W) / 2}" y="{H - 1}" class="tick" text-anchor="middle">evaluation #</text>')
    for x, y, isl, pid in points:
        c = PALETTE[(isl or 0) % len(PALETTE)] if isl is not None else "#000"
        out.append(f'<circle cx="{sx(x):.1f}" cy="{sy(y):.1f}" r="3" fill="{c}" fill-opacity="0.45">'
                   f'<title>{_esc(pid)}: fitness {y:.6g}</title></circle>')

    def step(series, color, width, dash=""):
        if not series:
            return
        d = []
        for i, (x, y) in enumerate(series):
            if i == 0:
                d.append(f"M{sx(x):.1f},{sy(y):.1f}")
            else:
                d.append(f"H{sx(x):.1f}V{sy(y):.1f}")
        d.append(f"H{sx(x1):.1f}")
        out.append(f'<path d="{" ".join(d)}" fill="none" stroke="{color}" stroke-width="{width}" {dash}/>')
    for isl, series in sorted(islands_best.items()):
        step(series, PALETTE[isl % len(PALETTE)], 1.5, 'stroke-opacity="0.8"')
    step(overall_best, "var(--fg)", 2.5)
    out.append("</svg>")
    legend = " ".join(f'<span class="sw" style="background:{PALETTE[i % len(PALETTE)]}"></span>Island {i}'
                      for i in sorted(islands_best))
    return "".join(out) + f'<div class="legend"><span class="sw" style="background:var(--fg)"></span>overall best {legend}</div>'


def _heatmap(grid: dict, nx: int, ny: int, fmin: float, fmax: float, fnames) -> str:
    cell = 22
    W, H = 40 + nx * cell, 30 + ny * cell
    out = [f'<svg viewBox="0 0 {W} {H}" width="{W}" height="{H}" class="heat">']
    for (i, j), (fit, pid) in grid.items():
        t = 0.5 if fmax == fmin else (fit - fmin) / (fmax - fmin)
        light = 85 - 50 * t
        out.append(f'<rect x="{40 + i * cell}" y="{(ny - 1 - j) * cell}" width="{cell - 2}" height="{cell - 2}" '
                   f'fill="hsl(215,70%,{light:.0f}%)"><title>{_esc(pid)}: {fit:.6g}</title></rect>')
    for i in range(nx):
        for j in range(ny):
            if (i, j) not in grid:
                out.append(f'<rect x="{40 + i * cell}" y="{(ny - 1 - j) * cell}" width="{cell - 2}" '
                           f'height="{cell - 2}" class="empty"/>')
    out.append(f'<text x="{40}" y="{H - 8}" class="tick">{_esc(fnames[0])} →</text>')
    if len(fnames) > 1:
        out.append(f'<text x="2" y="12" class="tick">{_esc(fnames[1])} ↑</text>')
    out.append("</svg>")
    return "".join(out)


def write_report(run_dir: Path) -> Path:
    from .controller import Controller   # local import to avoid a cycle
    from .database import ProgramDatabase
    from .fitness import FitnessModel
    import random

    run_dir = Path(run_dir)
    conn, run, meta, progs = _load(run_dir)
    cfg, lock = Controller.load_locked_config(run_dir)
    feature_names = [f.name for f in cfg.features]

    # rebuild grids read-only from the stored state
    class _RO:
        def __init__(self, c):
            self.conn = c
        def get_meta(self, k, d=None):
            return meta.get(k, d)
        load_programs = lambda self: _store_load_programs(conn)
        load_members = lambda self: [(r["island_id"], r["program_id"], r["joined_via"])
                                     for r in conn.execute("SELECT * FROM island_member ORDER BY rowid")]
        event = lambda self, *a, **k: None
    db = ProgramDatabase.load(cfg, _RO(conn), FitnessModel(cfg), random.Random(0))
    db.store = None

    counts = collections.Counter(p["status"] for p in progs.values())
    seed_id = meta.get("seed_id")
    best_id = meta.get("best_id")
    best = progs.get(best_id)
    seed = progs.get(seed_id)
    cost_by_model = {r["model_id"]: (r["c"], r["n"]) for r in conn.execute(
        "SELECT model_id, SUM(cost_usd) c, COUNT(*) n FROM llm_call GROUP BY model_id")}
    total_cost = sum(c for c, _ in cost_by_model.values())

    # fitness over evaluations
    ev = sorted((p for p in progs.values() if p["status"] == "evaluated" and p["eval_seq"] is not None
                 and p["eval_seq"] >= 0), key=lambda p: p["eval_seq"])
    points = [(p["eval_seq"], p["fitness"], p["island_id"], p["id"]) for p in ev]
    isl_best, overall = {}, []
    cur_isl: dict[int, float] = {}
    cur = None
    for x, y, isl, _ in points:
        if cur is None or y > cur:
            cur = y
            overall.append((x, y))
        targets = range(cfg.raw["islands"]["count"]) if isl is None else [isl]
        for i in targets:
            if i not in cur_isl or y > cur_isl[i]:
                cur_isl[i] = y
                isl_best.setdefault(i, []).append((x, y))

    # heatmaps
    heat_html = []
    fits = [db.programs[pid].fitness for isl in db.islands for pid in isl.grid.values()]
    fmin, fmax = (min(fits), max(fits)) if fits else (0, 0)
    nx = cfg.features[0].intervals
    ny = cfg.features[1].intervals if len(cfg.features) > 1 else 1
    for isl in db.islands:
        grid = {}
        for niche, pid in isl.grid.items():
            key = (niche[0], niche[1] if len(niche) > 1 else 0)
            p = db.programs[pid]
            if key not in grid or p.fitness > grid[key][0]:
                grid[key] = (p.fitness, pid)
        heat_html.append(f'<figure><figcaption>Island {isl.id} — {len(isl.grid)} Niches</figcaption>'
                         f'{_heatmap(grid, nx, ny, fmin, fmax, feature_names)}</figure>')

    # lineage
    lineage = []
    p = best
    while p is not None:
        lineage.append(p)
        p = progs.get(p["parent_id"]) if p["parent_id"] else None
    lin_rows = "".join(
        f"<tr><td>{_esc(q['id'])}</td><td>{_fmt(q['speedup'])}×</td><td>{_fmt(q['fitness'], 6)}</td>"
        f"<td>{_esc(q['model_id'] or 'seed')}</td><td class='rat'>{_esc((q['rationale'] or '')[:600])}</td></tr>"
        for q in lineage)

    # diff
    diff = ""
    if best and seed:
        d = difflib.unified_diff(seed["source"].splitlines(), best["source"].splitlines(),
                                 "seed", f"best ({best_id})", lineterm="")
        lines = []
        for line in d:
            cls = "add" if line.startswith("+") else "del" if line.startswith("-") else "hdr" if line.startswith("@@") else ""
            lines.append(f'<span class="{cls}">{_esc(line)}</span>')
        diff = "\n".join(lines) or "(identical)"

    # failure breakdown
    fail_stage = collections.Counter()
    fail_lines = collections.Counter()
    for r in conn.execute("SELECT s.stage, s.feedback FROM stage_result s JOIN program p ON p.id=s.program_id "
                          "WHERE s.passed=0"):
        fail_stage[r["stage"]] += 1
        first = next((ln.strip() for ln in (r["feedback"] or "").splitlines() if ln.strip()), "(no feedback)")
        fail_lines[first[:160]] += 1
    for p in progs.values():
        if p["status"] == "invalid":
            fail_stage["(proposal could not be applied)"] += 1
            fail_lines[(p["failure_reason"] or "")[:160]] += 1
    fail_rows = "".join(f"<tr><td>{_esc(k)}</td><td>{v}</td></tr>" for k, v in fail_stage.most_common())
    line_rows = "".join(f"<tr><td>{v}</td><td><code>{_esc(k)}</code></td></tr>" for k, v in fail_lines.most_common(10))

    # model comparison
    by_model = collections.defaultdict(lambda: {"n": 0, "ok": 0, "impr": 0})
    for p in progs.values():
        if not p["model_id"]:
            continue
        m = by_model[p["model_id"]]
        m["n"] += 1
        if p["status"] == "evaluated":
            m["ok"] += 1
            par = progs.get(p["parent_id"])
            if par and par["fitness"] is not None and p["fitness"] is not None and p["fitness"] > par["fitness"]:
                m["impr"] += 1
    model_rows = "".join(
        f"<tr><td>{_esc(mid)}</td><td>{m['n']}</td><td>{(m['ok'] / m['n'] * 100 if m['n'] else 0):.0f} %</td>"
        f"<td>{m['impr']}</td><td>${cost_by_model.get(mid, (0, 0))[0]:.4f}</td></tr>"
        for mid, m in sorted(by_model.items()))

    best_scores = ""
    if best:
        rows = conn.execute(
            "SELECT sc.name, sc.value, sc.stderr, s.attempt FROM score sc JOIN stage_result s ON s.id=sc.stage_result_id "
            "WHERE s.program_id=? AND s.passed=1 ORDER BY sc.name, s.attempt", (best_id,)).fetchall()
        bp = db.programs.get(best_id)
        merged = bp.scores if bp else {}
        best_scores = "".join(
            f"<tr><td>{_esc(n)}</td><td>{_fmt(s.value, 6)}</td><td>{_fmt(s.stderr, 3)}</td>"
            f"<td>{_fmt(db.seed_scores[n].value, 6) if db.seed_scores and n in db.seed_scores else '–'}</td></tr>"
            for n, s in sorted(merged.items()))

    status_counts = " · ".join(f"{k}: <b>{v}</b>" for k, v in sorted(counts.items()))
    title = f"Evolver report: {run['problem_name']}"
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_esc(title)}</title>
<style>
:root {{ --bg:#fbfbfa; --fg:#1d1d1f; --muted:#666; --line:#ddd; --card:#fff; --add:#e6f4ea; --del:#fdecea; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#16171a; --fg:#e8e8ea; --muted:#9a9aa0; --line:#33343a;
  --card:#1e1f23; --add:#1d3a27; --del:#45201e; }} }}
body {{ background:var(--bg); color:var(--fg); font:15px/1.5 system-ui,sans-serif; margin:0 auto; max-width:980px; padding:16px; }}
h1 {{ font-size:1.5rem; margin:.5rem 0 }} h2 {{ font-size:1.15rem; margin-top:2rem; border-bottom:1px solid var(--line); }}
table {{ border-collapse:collapse; width:100%; font-size:.9rem }} td,th {{ border-bottom:1px solid var(--line); padding:4px 8px; text-align:left; vertical-align:top }}
.kpis {{ display:flex; flex-wrap:wrap; gap:12px }} .kpi {{ background:var(--card); border:1px solid var(--line); border-radius:8px; padding:10px 14px; min-width:140px }}
.kpi b {{ display:block; font-size:1.35rem }} .muted {{ color:var(--muted) }}
svg.chart {{ width:100%; height:auto; background:var(--card); border:1px solid var(--line); border-radius:8px }}
.grid {{ stroke:var(--line) }} .tick {{ fill:var(--muted); font-size:11px }}
.legend {{ font-size:.85rem; color:var(--muted); margin-top:4px }} .sw {{ display:inline-block; width:10px; height:10px; border-radius:2px; margin:0 4px 0 10px }}
.heats {{ display:flex; flex-wrap:wrap; gap:16px }} figure {{ margin:0 }} figcaption {{ font-size:.85rem; color:var(--muted) }}
rect.empty {{ fill:var(--line); opacity:.4 }}
pre.diff {{ background:var(--card); border:1px solid var(--line); border-radius:8px; padding:10px; overflow-x:auto; font-size:.8rem }}
.add {{ background:var(--add); display:block }} .del {{ background:var(--del); display:block }} .hdr {{ color:var(--muted); display:block }}
td.rat {{ font-size:.82rem; white-space:pre-wrap }} .scroll {{ overflow-x:auto }}
</style></head><body>
<h1>{_esc(title)}</h1>
<p class="muted">Run {_esc(run['id'])} · status {_esc(run['status'])} · started {_esc(run['started_at'])} · duration {meta.get('elapsed_s', 0):.0f} s</p>
<div class="kpis">
<div class="kpi"><span class="muted">Best speedup</span><b>{_fmt(best['speedup'] if best else None)}×</b></div>
<div class="kpi"><span class="muted">Best fitness</span><b>{_fmt(best['fitness'] if best else None, 6)}</b></div>
<div class="kpi"><span class="muted">Programs</span><b>{len(progs)}</b></div>
<div class="kpi"><span class="muted">LLM cost</span><b>${total_cost:.4f}</b></div>
</div>
<p>{status_counts}</p>
<h2>Best Program ({_esc(best_id)}) Scores</h2>
<div class="scroll"><table><tr><th>Score</th><th>value</th><th>stderr</th><th>Seed</th></tr>{best_scores}</table></div>
<h2>Fitness over evaluations</h2>
{_fitness_svg(points, isl_best, overall)}
<h2>Niche heatmaps (Elite Fitness per Niche)</h2>
<div class="heats">{''.join(heat_html)}</div>
<h2>Lineage of the best Program</h2>
<div class="scroll"><table><tr><th>Program</th><th>speedup</th><th>fitness</th><th>model</th><th>rationale</th></tr>{lin_rows}</table></div>
<h2>Diff from the Seed to the best Program</h2>
<pre class="diff">{diff}</pre>
<h2>Failures</h2>
<div class="scroll"><table><tr><th>Stage</th><th>failures</th></tr>{fail_rows}</table></div>
<p class="muted">Most common feedback lines:</p>
<div class="scroll"><table><tr><th>count</th><th>first feedback line</th></tr>{line_rows}</table></div>
<h2>Model comparison</h2>
<div class="scroll"><table><tr><th>model</th><th>Proposals</th><th>evaluated OK</th><th>improved on Parent</th><th>cost</th></tr>{model_rows}</table></div>
</body></html>"""
    out = run_dir / "report.html"
    out.write_text(page)
    conn.close()
    return out


def _store_load_programs(conn: sqlite3.Connection):
    from .store import RunStore
    fake = RunStore.__new__(RunStore)
    fake.conn = conn
    return RunStore.load_programs(fake)
