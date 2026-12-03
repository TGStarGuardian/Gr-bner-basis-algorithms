"""Live terminal dashboard (spec §18). Reads Controller state; never writes."""

from __future__ import annotations

import asyncio
import collections

from rich.console import Group
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

SPARK = "▁▂▃▄▅▆▇█"


def sparkline(vals: list[float], width: int = 40) -> str:
    if not vals:
        return ""
    vals = vals[-width:]
    lo, hi = min(vals), max(vals)
    if hi == lo:
        return SPARK[-1] * len(vals)
    return "".join(SPARK[int((v - lo) / (hi - lo) * (len(SPARK) - 1))] for v in vals)


class Dashboard:
    def __init__(self, ctl):
        self.ctl = ctl
        self.events: collections.deque = collections.deque(maxlen=10)
        self.best_hist: list[float] = []
        ctl.store.event_listeners.append(self._on_event)

    def _on_event(self, rec: dict) -> None:
        if rec["type"] in ("stage_started",):
            return
        brief = {k: v for k, v in rec.items() if k not in ("ts", "type", "features", "cuts")}
        self.events.append(f"{rec['ts'][11:19]} {rec['type']:<20} " + " ".join(f"{k}={v}" for k, v in brief.items())[:110])

    def render(self):
        s = self.ctl.snapshot()
        if s["best_fitness"] is not None and (not self.best_hist or self.best_hist[-1] != s["best_fitness"]):
            self.best_hist.append(s["best_fitness"])
        head = Table.grid(padding=(0, 2))
        sp = f"{s['best_speedup']:.3f}×" if s["best_speedup"] else "–"
        bf = f"{s['best_fitness']:.6g}" if s["best_fitness"] is not None else "–"
        head.add_row(f"[b]Best[/b] {s['best_id'] or '–'}  fitness {bf}  speedup {sp}",
                     sparkline(self.best_hist))
        head.add_row(f"Evaluations {s['evaluations']}/{s['max_evaluations']}   "
                     f"Cost ${s['cost']:.4f}/${s['max_cost']:.2f}   Elapsed {s['elapsed_s']:.0f} s",
                     ("[yellow]PAUSED (LLM errors)[/]" if s["paused"] else "")
                     + ("[red] stopping…[/]" if s["stopping"] else ""))
        head.add_row(f"LLM calls in flight {s['in_flight']}   queued {s['queued']}   evaluating {s['evaluating']}",
                     "  ".join(f"{k} {v}" for k, v in s["statuses"].items()))
        isl = Table("Island", "best fitness", "Niches", "members", box=None)
        for i in s["islands"]:
            isl.add_row(str(i["id"]), f"{i['best']:.6g}" if i["best"] is not None else "–",
                        str(i["niches"]), str(i["members"]))
        res = Table("Resource", "in use", box=None)
        for r, (u, c) in s["resources"].items():
            res.add_row(r, f"{u}/{c}")
        row = Table.grid(padding=(0, 4))
        row.add_row(isl, res)
        return Panel(Group(head, Text(""), row, Text(""), Text("\n".join(self.events), style="dim")),
                     title=f"Evolver — {s['run_id']}")

    async def run(self) -> None:
        with Live(self.render(), refresh_per_second=4, transient=False) as live:
            try:
                while True:
                    await asyncio.sleep(0.5)
                    live.update(self.render())
            except asyncio.CancelledError:
                live.update(self.render())
                raise
