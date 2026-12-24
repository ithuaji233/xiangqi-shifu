"""SQLite 归档层：sessions / positions / analyses / probe_runs。

- 所有写入走同一把进程内锁 + WAL，避免流水线线程与请求线程并发写冲突；
- probe_runs 保留每步精确 UCI 命令与原始输出（R5 可复现 / 重放验证的数据源）。
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at REAL NOT NULL,
    profile_id TEXT DEFAULT '',
    title TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS positions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL,
    created_at REAL NOT NULL,
    ply INTEGER DEFAULT 0,
    fen TEXT NOT NULL,
    side TEXT DEFAULT 'w',
    board_fen TEXT DEFAULT '',
    confidence REAL DEFAULT 1.0,
    countdown TEXT,
    profile_id TEXT DEFAULT '',
    recognition_json TEXT DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS analyses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL,
    position_id INTEGER,
    created_at REAL NOT NULL,
    fen TEXT NOT NULL,
    side TEXT DEFAULT 'w',
    chain_level TEXT DEFAULT 'standard',
    bestmove TEXT,
    ponder TEXT,
    engine_version TEXT DEFAULT '',
    lines_json TEXT DEFAULT '[]',
    trajectory_json TEXT DEFAULT '[]',
    chain_json TEXT DEFAULT '{}',
    facts_json TEXT DEFAULT '{}',
    commentary_text TEXT DEFAULT '',
    commentary_json TEXT DEFAULT '{}',
    recognition_json TEXT DEFAULT '{}',
    elapsed_json TEXT DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS probe_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    analysis_id INTEGER NOT NULL,
    step_id TEXT NOT NULL,
    probe TEXT DEFAULT '',
    commands_json TEXT DEFAULT '[]',
    raw_lines_json TEXT DEFAULT '[]',
    verdict TEXT DEFAULT '',
    measurement_json TEXT DEFAULT '{}',
    elapsed_ms INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_positions_session ON positions(session_id);
CREATE INDEX IF NOT EXISTS idx_analyses_session ON analyses(session_id);
CREATE INDEX IF NOT EXISTS idx_probe_runs_analysis ON probe_runs(analysis_id, step_id);
"""


def _dumps(obj: Any) -> str:
    if obj is None:
        return "null"
    if hasattr(obj, "model_dump"):
        obj = obj.model_dump(by_alias=True)
    elif hasattr(obj, "to_dict"):
        obj = obj.to_dict()
    return json.dumps(obj, ensure_ascii=False, default=str)


def _loads(text: str | None, default: Any) -> Any:
    if not text:
        return default
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return default


class Store:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        with self._lock:
            conn = self._conn()
            try:
                conn.executescript(SCHEMA)
                conn.commit()
            finally:
                conn.close()

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), timeout=15.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    # ------------------------------------------------------------------ sessions
    def create_session(self, profile_id: str = "", title: str = "") -> int:
        with self._lock:
            conn = self._conn()
            try:
                cur = conn.execute(
                    "INSERT INTO sessions(created_at, profile_id, title) VALUES (?,?,?)",
                    (time.time(), profile_id, title),
                )
                conn.commit()
                return int(cur.lastrowid)
            finally:
                conn.close()

    def latest_session(self) -> int | None:
        with self._lock:
            conn = self._conn()
            try:
                row = conn.execute("SELECT id FROM sessions ORDER BY id DESC LIMIT 1").fetchone()
                return int(row["id"]) if row else None
            finally:
                conn.close()

    # ------------------------------------------------------------------ positions
    def add_position(
        self,
        session_id: int,
        *,
        fen: str,
        side: str = "w",
        board_fen: str = "",
        ply: int = 0,
        confidence: float = 1.0,
        countdown: str | None = None,
        profile_id: str = "",
        recognition: Any = None,
    ) -> int:
        with self._lock:
            conn = self._conn()
            try:
                cur = conn.execute(
                    "INSERT INTO positions(session_id, created_at, ply, fen, side, board_fen, confidence,"
                    " countdown, profile_id, recognition_json) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        session_id, time.time(), int(ply), fen, side, board_fen,
                        float(confidence), countdown, profile_id, _dumps(recognition or {}),
                    ),
                )
                conn.commit()
                return int(cur.lastrowid)
            finally:
                conn.close()

    # ------------------------------------------------------------------ analyses
    def add_analysis(
        self,
        session_id: int,
        position_id: int | None,
        *,
        fen: str,
        side: str = "w",
        chain_level: str = "standard",
        bestmove: str | None = None,
        ponder: str | None = None,
        engine_version: str = "",
        lines: Any = None,
        trajectory: Any = None,
        chain: Any = None,
        facts: Any = None,
        commentary_text: str = "",
        commentary: Any = None,
        recognition: Any = None,
        elapsed: Any = None,
    ) -> int:
        with self._lock:
            conn = self._conn()
            try:
                cur = conn.execute(
                    "INSERT INTO analyses(session_id, position_id, created_at, fen, side, chain_level,"
                    " bestmove, ponder, engine_version, lines_json, trajectory_json, chain_json, facts_json,"
                    " commentary_text, commentary_json, recognition_json, elapsed_json)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        session_id, position_id, time.time(), fen, side, chain_level,
                        bestmove, ponder, engine_version,
                        _dumps(lines if lines is not None else []),
                        _dumps(trajectory if trajectory is not None else []),
                        _dumps(chain if chain is not None else {}),
                        _dumps(facts if facts is not None else {}),
                        commentary_text or "", _dumps(commentary or {}),
                        _dumps(recognition or {}), _dumps(elapsed or {}),
                    ),
                )
                conn.commit()
                return int(cur.lastrowid)
            finally:
                conn.close()

    def add_probe_runs(self, analysis_id: int, results: list[Any]) -> None:
        """results: 探针结果对象（ProbeResult）列表，含 step_id/probe/commands/raw_lines 等。"""
        rows = []
        for r in results or []:
            get = (lambda k, d=None: getattr(r, k, d)) if not isinstance(r, dict) else (lambda k, d=None, _r=r: _r.get(k, d))
            step_id = get("step_id")
            if not step_id:
                continue
            rows.append((
                analysis_id, str(step_id), str(get("probe", "") or ""),
                _dumps(list(get("commands", []) or [])),
                _dumps(list(get("raw_lines", []) or [])),
                str(get("verdict", "") or ""),
                _dumps(get("measurement", {}) or {}),
                int(get("elapsed_ms", 0) or 0),
            ))
        if not rows:
            return
        with self._lock:
            conn = self._conn()
            try:
                conn.executemany(
                    "INSERT INTO probe_runs(analysis_id, step_id, probe, commands_json, raw_lines_json,"
                    " verdict, measurement_json, elapsed_ms) VALUES (?,?,?,?,?,?,?,?)",
                    rows,
                )
                conn.commit()
            finally:
                conn.close()

    # ------------------------------------------------------------------ 查询
    def _row_to_analysis(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": int(row["id"]),
            "session_id": int(row["session_id"]),
            "position_id": row["position_id"],
            "created_at": float(row["created_at"]),
            "fen": row["fen"],
            "side": row["side"],
            "chain_level": row["chain_level"],
            "bestmove": row["bestmove"],
            "ponder": row["ponder"],
            "engine_version": row["engine_version"],
            "lines": _loads(row["lines_json"], []),
            "trajectory": _loads(row["trajectory_json"], []),
            "chain": _loads(row["chain_json"], {}),
            "facts": _loads(row["facts_json"], {}),
            "commentary_text": row["commentary_text"] or "",
            "commentary": _loads(row["commentary_json"], {}),
            "recognition": _loads(row["recognition_json"], {}),
            "elapsed": _loads(row["elapsed_json"], {}),
        }

    def get_analysis(self, analysis_id: int) -> dict[str, Any] | None:
        with self._lock:
            conn = self._conn()
            try:
                row = conn.execute("SELECT * FROM analyses WHERE id=?", (int(analysis_id),)).fetchone()
                return self._row_to_analysis(row) if row else None
            finally:
                conn.close()

    def latest_analysis(self, session_id: int | None = None) -> dict[str, Any] | None:
        with self._lock:
            conn = self._conn()
            try:
                if session_id is not None:
                    row = conn.execute(
                        "SELECT * FROM analyses WHERE session_id=? ORDER BY id DESC LIMIT 1", (int(session_id),)
                    ).fetchone()
                else:
                    row = conn.execute("SELECT * FROM analyses ORDER BY id DESC LIMIT 1").fetchone()
                return self._row_to_analysis(row) if row else None
            finally:
                conn.close()

    def history(self, session_id: int | None = None, limit: int = 200) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._conn()
            try:
                if session_id is not None:
                    rows = conn.execute(
                        "SELECT * FROM analyses WHERE session_id=? ORDER BY id ASC LIMIT ?",
                        (int(session_id), int(limit)),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT * FROM analyses ORDER BY id ASC LIMIT ?", (int(limit),)
                    ).fetchall()
            finally:
                conn.close()
        out: list[dict[str, Any]] = []
        for row in rows:
            data = self._row_to_analysis(row)
            out.append(self.summary_of(data))
        return out

    @staticmethod
    def summary_of(data: dict[str, Any]) -> dict[str, Any]:
        facts = data.get("facts") or {}
        replies = facts.get("our_replies") or [] if isinstance(facts, dict) else []
        top = replies[0] if replies else {}
        opp = facts.get("opponent_last_move") if isinstance(facts, dict) else None
        intents = facts.get("intent_candidates") if isinstance(facts, dict) else None
        intent = str(intents[0].get("id", "")) if intents else ""
        commentary = data.get("commentary") or {}
        return {
            "id": data.get("id"),
            "created_at": data.get("created_at"),
            "fen": data.get("fen", ""),
            "side": data.get("side", "w"),
            "bestmove": data.get("bestmove"),
            "bestmove_cn": top.get("cn", ""),
            "opponent_move_cn": (opp or {}).get("cn", "") if isinstance(opp, dict) else "",
            "intent": intent,
            "score_red": top.get("score_red"),
            "score_type": "mate" if top.get("mate") is not None else ("cp" if top.get("score_red") is not None else None),
            "degraded": bool(commentary.get("degraded")) if isinstance(commentary, dict) else False,
            "commentary_head": (data.get("commentary_text") or "").split("\n")[0][:80],
            "countdown": (data.get("recognition") or {}).get("countdown") if isinstance(data.get("recognition"), dict) else None,
            "chain_steps": len(((data.get("chain") or {}).get("steps") or [])) if isinstance(data.get("chain"), dict) else 0,
        }

    def get_probe_run(self, analysis_id: int | None, step_id: str) -> dict[str, Any] | None:
        if analysis_id is None:
            return None
        with self._lock:
            conn = self._conn()
            try:
                row = conn.execute(
                    "SELECT * FROM probe_runs WHERE analysis_id=? AND step_id=? ORDER BY id DESC LIMIT 1",
                    (int(analysis_id), str(step_id)),
                ).fetchone()
            finally:
                conn.close()
        if not row:
            return None
        return {
            "analysis_id": int(row["analysis_id"]),
            "step_id": row["step_id"],
            "probe": row["probe"],
            "commands": _loads(row["commands_json"], []),
            "raw_lines": _loads(row["raw_lines_json"], []),
            "verdict": row["verdict"],
            "measurement": _loads(row["measurement_json"], {}),
            "elapsed_ms": int(row["elapsed_ms"] or 0),
        }

    def probe_runs(self, analysis_id: int) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._conn()
            try:
                rows = conn.execute(
                    "SELECT * FROM probe_runs WHERE analysis_id=? ORDER BY id ASC", (int(analysis_id),)
                ).fetchall()
            finally:
                conn.close()
        return [
            {
                "step_id": r["step_id"],
                "probe": r["probe"],
                "commands": _loads(r["commands_json"], []),
                "raw_lines": _loads(r["raw_lines_json"], []),
                "verdict": r["verdict"],
                "measurement": _loads(r["measurement_json"], {}),
                "elapsed_ms": int(r["elapsed_ms"] or 0),
            }
            for r in rows
        ]
