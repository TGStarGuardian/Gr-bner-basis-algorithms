"""SQLite persistence of the Archive (spec §11.1) and the events log (§11.2)."""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

from .program import Program, now_iso
from .scores import Score, StageResult

SCHEMA = """
CREATE TABLE IF NOT EXISTS run (
  id TEXT PRIMARY KEY, problem_name TEXT, config_toml TEXT, random_seed INTEGER,
  evolver_version TEXT, status TEXT, started_at TEXT
);
CREATE TABLE IF NOT EXISTS run_meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS program (
  id TEXT PRIMARY KEY, parent_id TEXT REFERENCES program(id), island_id INTEGER, status TEXT,
  source TEXT, blocks_hash TEXT, proposal_text TEXT, proposal_format TEXT, rationale TEXT,
  failure_reason TEXT, fitness REAL, fitness_stderr REAL, speedup REAL, features_json TEXT,
  model_id TEXT, template_version TEXT, iteration INTEGER, created_at TEXT, eval_seq INTEGER
);
CREATE INDEX IF NOT EXISTS program_hash ON program(blocks_hash);
CREATE TABLE IF NOT EXISTS stage_result (
  id INTEGER PRIMARY KEY AUTOINCREMENT, program_id TEXT REFERENCES program(id), stage TEXT,
  attempt INTEGER, passed INTEGER, feedback TEXT, duration_s REAL, exit_code INTEGER, started_at TEXT
);
CREATE TABLE IF NOT EXISTS score (
  stage_result_id INTEGER REFERENCES stage_result(id), name TEXT, value REAL, stderr REAL, n INTEGER
);
CREATE TABLE IF NOT EXISTS island_member (
  island_id INTEGER, program_id TEXT REFERENCES program(id), joined_via TEXT, joined_at TEXT,
  PRIMARY KEY (island_id, program_id)
);
CREATE TABLE IF NOT EXISTS llm_call (
  id INTEGER PRIMARY KEY AUTOINCREMENT, program_id TEXT REFERENCES program(id), model_id TEXT,
  input_tokens INTEGER, output_tokens INTEGER, cached_tokens INTEGER, cost_usd REAL,
  latency_s REAL, error TEXT, purpose TEXT
);
CREATE TABLE IF NOT EXISTS inspiration_link (
  child_id TEXT REFERENCES program(id), inspiration_id TEXT REFERENCES program(id), position INTEGER
);
CREATE TABLE IF NOT EXISTS migration (
  id INTEGER PRIMARY KEY AUTOINCREMENT, program_id TEXT REFERENCES program(id),
  from_island INTEGER, to_island INTEGER, at TEXT
);
"""

PROGRAM_COLS = [
    "id", "parent_id", "island_id", "status", "source", "blocks_hash", "proposal_text",
    "proposal_format", "rationale", "failure_reason", "fitness", "fitness_stderr", "speedup",
    "features_json", "model_id", "template_version", "iteration", "created_at", "eval_seq",
]


def connect(path: Path, readonly: bool = False) -> sqlite3.Connection:
    if readonly:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    else:
        conn = sqlite3.connect(path)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
    conn.row_factory = sqlite3.Row
    return conn


class RunStore:
    """Single writer: only the ProgramDatabase / Controller in the Run's event loop write here."""

    def __init__(self, run_dir: Path):
        self.run_dir = run_dir
        self.conn = connect(run_dir / "run.sqlite")
        self.conn.executescript(SCHEMA)
        self.conn.commit()
        self._events = open(run_dir / "events.jsonl", "a", buffering=1)
        self._lock = threading.Lock()
        self.event_listeners: list = []

    def close(self) -> None:
        self.conn.commit()
        self.conn.close()
        self._events.close()

    # ---- events -----------------------------------------------------------
    def event(self, type_: str, **fields: Any) -> None:
        rec = {"ts": now_iso(), "type": type_, **fields}
        with self._lock:
            self._events.write(json.dumps(rec, default=str) + "\n")
        for cb in self.event_listeners:
            cb(rec)

    # ---- run --------------------------------------------------------------
    def create_run(self, run_id: str, problem_name: str, config_toml: str, seed: int, version: str) -> None:
        self.conn.execute(
            "INSERT INTO run VALUES (?,?,?,?,?,?,?)",
            (run_id, problem_name, config_toml, seed, version, "running", now_iso()))
        self.conn.commit()

    def set_run_status(self, status: str) -> None:
        self.conn.execute("UPDATE run SET status=?", (status,))
        self.conn.commit()

    def get_meta(self, key: str, default: Any = None) -> Any:
        row = self.conn.execute("SELECT value FROM run_meta WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set_meta(self, key: str, value: Any) -> None:
        self.conn.execute("INSERT OR REPLACE INTO run_meta VALUES (?,?)", (key, json.dumps(value)))
        self.conn.commit()

    # ---- programs ---------------------------------------------------------
    def _row(self, p: Program) -> tuple:
        return (p.id, p.parent_id, p.island_id, p.status, p.source, p.blocks_hash, p.proposal_text,
                p.proposal_format, p.rationale, p.failure_reason, p.fitness, p.fitness_stderr,
                p.speedup, json.dumps(list(p.features)) if p.features is not None else None,
                p.model_id, p.template_version, p.iteration, p.created_at, p.eval_seq)

    def save_program(self, p: Program) -> None:
        self.conn.execute(
            f"INSERT OR REPLACE INTO program ({','.join(PROGRAM_COLS)}) VALUES ({','.join('?' * len(PROGRAM_COLS))})",
            self._row(p))
        self.conn.commit()

    def save_stage_result(self, program_id: str, r: StageResult) -> None:
        cur = self.conn.execute(
            "INSERT INTO stage_result (program_id, stage, attempt, passed, feedback, duration_s, exit_code, started_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (program_id, r.stage, r.attempt, int(r.passed), r.feedback, r.duration_s, r.exit_code, r.started_at))
        sid = cur.lastrowid
        self.conn.executemany(
            "INSERT INTO score VALUES (?,?,?,?,?)",
            [(sid, name, s.value, s.stderr, s.n) for name, s in r.scores.items()])
        self.conn.commit()

    def add_member(self, island: int, program_id: str, via: str) -> None:
        self.conn.execute("INSERT OR IGNORE INTO island_member VALUES (?,?,?,?)",
                          (island, program_id, via, now_iso()))
        self.conn.commit()

    def clear_island(self, island: int) -> None:
        self.conn.execute("DELETE FROM island_member WHERE island_id=?", (island,))
        self.conn.commit()

    def add_llm_call(self, program_id: str | None, model_id: str, input_tokens: int, output_tokens: int,
                     cached_tokens: int, cost: float, latency: float, error: str | None,
                     purpose: str = "proposal") -> int:
        cur = self.conn.execute(
            "INSERT INTO llm_call (program_id, model_id, input_tokens, output_tokens, cached_tokens, cost_usd,"
            " latency_s, error, purpose) VALUES (?,?,?,?,?,?,?,?,?)",
            (program_id, model_id, input_tokens, output_tokens, cached_tokens, cost, latency, error, purpose))
        self.conn.commit()
        return cur.lastrowid

    def add_inspirations(self, child_id: str, ids: list[str]) -> None:
        self.conn.executemany("INSERT INTO inspiration_link VALUES (?,?,?)",
                              [(child_id, i, n) for n, i in enumerate(ids)])
        self.conn.commit()

    def add_migration(self, program_id: str, src: int, dst: int) -> None:
        self.conn.execute("INSERT INTO migration (program_id, from_island, to_island, at) VALUES (?,?,?,?)",
                          (program_id, src, dst, now_iso()))
        self.conn.commit()

    def total_cost(self) -> float:
        return self.conn.execute("SELECT COALESCE(SUM(cost_usd),0) FROM llm_call").fetchone()[0]

    # ---- loading ----------------------------------------------------------
    def load_programs(self) -> list[Program]:
        progs: dict[str, Program] = {}
        for row in self.conn.execute("SELECT * FROM program ORDER BY iteration, created_at"):
            d = dict(row)
            feats = json.loads(d.pop("features_json")) if d["features_json"] else None
            p = Program(**{k: d[k] for k in PROGRAM_COLS if k != "features_json"},
                        features=tuple(feats) if feats is not None else None)
            progs[p.id] = p
        scores: dict[int, dict[str, Score]] = {}
        for row in self.conn.execute("SELECT * FROM score"):
            scores.setdefault(row["stage_result_id"], {})[row["name"]] = Score(row["value"], row["stderr"], row["n"])
        for row in self.conn.execute("SELECT * FROM stage_result ORDER BY id"):
            if row["program_id"] in progs:
                progs[row["program_id"]].stage_results.append(StageResult(
                    stage=row["stage"], attempt=row["attempt"], passed=bool(row["passed"]),
                    scores=scores.get(row["id"], {}), feedback=row["feedback"] or "",
                    duration_s=row["duration_s"] or 0.0, exit_code=row["exit_code"],
                    started_at=row["started_at"] or ""))
        return list(progs.values())

    def load_members(self) -> list[tuple[int, str, str]]:
        return [(r["island_id"], r["program_id"], r["joined_via"])
                for r in self.conn.execute("SELECT * FROM island_member ORDER BY rowid")]
