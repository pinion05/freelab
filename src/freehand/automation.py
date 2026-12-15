"""Scheduled JavaScript automations for the local web UI.

State lives in $FREEHAND_HOME/automation.json: {"automations": [...]}.
Every run executes the script with Node.js. The event is available to the script as the global `event`
(and its alias `payload`).
"""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from freehand import session

INTERVAL_RE = re.compile(r"every\s+(\d+)\s*(s|m|h|d)", re.IGNORECASE)
MAX_OUTPUT = 20000
POLL_S = 1.0


def _home() -> Path:
    return session.sessions_dir().parent


def _cron_values(part: str, lo: int, hi: int) -> set[int]:
    values: set[int] = set()
    for chunk in part.split(","):
        chunk = chunk.strip()
        if not chunk:
            raise ValueError("Empty cron field.")
        step = 1
        if "/" in chunk:
            chunk, raw_step = chunk.split("/", 1)
            if not raw_step.isdigit() or int(raw_step) <= 0:
                raise ValueError("Invalid cron step.")
            step = int(raw_step)
        if chunk in ("*", "?"):
            start, end = lo, hi
        elif "-" in chunk:
            raw_a, raw_b = chunk.split("-", 1)
            if not (raw_a.isdigit() and raw_b.isdigit()):
                raise ValueError("Invalid cron range.")
            start, end = int(raw_a), int(raw_b)
        elif chunk.isdigit():
            start = end = int(chunk)
        else:
            raise ValueError("Invalid cron value.")
        if start < lo or end > hi or start > end:
            raise ValueError("Cron value out of range.")
        values.update(range(start, end + 1, step))
    if not values:
        raise ValueError("Empty cron field.")
    return values


def parse_schedule(expr: str) -> tuple[str, Any]:
    """Parse 'every 30s/5m/1h/1d' or a five-field cron expression (min hour day month weekday)."""
    text = " ".join(str(expr or "").split())
    m = INTERVAL_RE.fullmatch(text)
    if m:
        seconds = int(m.group(1)) * {"s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(2).lower()]
        if seconds < 5:
            raise ValueError("An interval must be at least 5s.")
        return "interval", seconds
    parts = text.split()
    if len(parts) != 5:
        raise ValueError("Schedule must be a 5-field cron expression, or 'every 30s' / 'every 5m' / 'every 1h'.")
    minute = _cron_values(parts[0], 0, 59)
    hour = _cron_values(parts[1], 0, 23)
    dom = _cron_values(parts[2], 1, 31)
    month = _cron_values(parts[3], 1, 12)
    dow = {0 if d == 7 else d for d in _cron_values(parts[4], 0, 7)}
    return "cron", (minute, hour, dom, month, dow, parts[2] in ("*", "?"), parts[4] in ("*", "?"))


def next_run(expr: str, after: float) -> float:
    """Timestamp of the first firing strictly after *after*."""
    kind, spec = parse_schedule(expr)
    if kind == "interval":
        return after + spec
    minute, hour, dom, month, dow, dom_any, dow_any = spec
    t = datetime.fromtimestamp(after).replace(second=0, microsecond=0) + timedelta(minutes=1)
    stop = t + timedelta(days=366 * 5)
    while t < stop:
        if t.month not in month:
            if t.month == 12:
                t = t.replace(year=t.year + 1, month=1, day=1, hour=0, minute=0)
            else:
                t = t.replace(month=t.month + 1, day=1, hour=0, minute=0)
            continue
        cron_dow = (t.weekday() + 1) % 7
        dom_match = t.day in dom
        dow_match = cron_dow in dow
        if dom_any and dow_any:
            day_ok = True
        elif dom_any:
            day_ok = dow_match
        elif dow_any:
            day_ok = dom_match
        else:
            day_ok = dom_match or dow_match
        if not day_ok:
            t = (t + timedelta(days=1)).replace(hour=0, minute=0)
            continue
        if t.hour not in hour:
            t = (t + timedelta(hours=1)).replace(minute=0)
            continue
        if t.minute not in minute:
            t += timedelta(minutes=1)
            continue
        return t.timestamp()
    raise ValueError("That schedule does not fire within five years.")


def _run_js(code: str, event: dict[str, Any], timeout_s: int) -> dict[str, Any]:
    node = shutil.which("node") or "/usr/bin/node"
    preamble = (
        "const __fhfs = require('fs');\n"
        "let __fhraw = '';\n"
        "try { __fhraw = __fhfs.readFileSync(0, 'utf8'); } catch (e) {}\n"
        "let __fhevent = {};\n"
        "try { __fhevent = __fhraw ? JSON.parse(__fhraw) : {}; } catch (e) { __fhevent = { raw: __fhraw }; }\n"
        "globalThis.event = __fhevent;\n"
        "globalThis.payload = __fhevent;\n"
    )
    with tempfile.TemporaryDirectory(prefix="freehand-js-") as td:
        script = Path(td) / "run.js"
        script.write_text(preamble + "\n" + code, encoding="utf-8")
        try:
            proc = subprocess.run(
                [node, str(script)], input=json.dumps(event or {}, ensure_ascii=False),
                capture_output=True, text=True, timeout=timeout_s, cwd=str(Path.home()),
                env={**os.environ, "FREEHAND_HOME": str(_home())},
            )
        except subprocess.TimeoutExpired as exc:
            out = exc.stdout.decode() if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            err = exc.stderr.decode() if isinstance(exc.stderr, bytes) else (exc.stderr or "")
            return {"exit_code": -1, "stdout": out[-MAX_OUTPUT:],
                    "stderr": (err + f"\nTimed out after {timeout_s}s").strip()[-MAX_OUTPUT:], "timed_out": True}
        except OSError as exc:
            return {"exit_code": -1, "stdout": "", "stderr": str(exc)[-MAX_OUTPUT:], "timed_out": False}
        return {"exit_code": proc.returncode, "stdout": proc.stdout[-MAX_OUTPUT:],
                "stderr": proc.stderr[-MAX_OUTPUT:], "timed_out": False}


class Automation:
    """Owns automation.json and the scheduler thread."""

    def __init__(self, hub: Any) -> None:
        self.hub = hub
        self.path = _home() / "automation.json"
        self.lock = threading.RLock()
        self._running: set[str] = set()
        self._data = self._load()
        self._thread = threading.Thread(target=self._loop, name="freehand-automation", daemon=True)
        self._thread.start()

    # ---- storage ------------------------------------------------------------------------------------------------ #
    def _load(self) -> dict[str, Any]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        if not isinstance(raw, dict):
            raw = {}
        return {"automations": [x for x in (raw.get("automations") or []) if isinstance(x, dict)]}

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(self._data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def _index(self, item_id: str) -> int | None:
        for i, item in enumerate(self._data["automations"]):
            if item.get("id") == item_id:
                return i
        return None

    def _clean(self, raw: dict[str, Any], existing: dict[str, Any] | None) -> dict[str, Any]:
        base = dict(existing or {})
        timeout = raw.get("timeout_s", base.get("timeout_s", 30))
        try:
            timeout = int(timeout)
        except (TypeError, ValueError):
            raise ValueError("Timeout must be a whole number of seconds.") from None
        timeout = max(1, min(timeout, 600))
        name = " ".join(str(raw.get("name", base.get("name", ""))).split())[:120]
        code = str(raw.get("code", base.get("code", "")))
        if len(code) > 200_000:
            raise ValueError("The script is too long (200 KB max).")
        if not code.strip():
            raise ValueError("Write some JavaScript to run.")
        enabled = bool(raw.get("enabled", base.get("enabled", True)))
        schedule = " ".join(str(raw.get("schedule", base.get("schedule", ""))).split())
        parse_schedule(schedule)
        out = {**base, "name": name or "Automation", "code": code, "enabled": enabled, "timeout_s": timeout,
               "id": base.get("id") or secrets.token_hex(4), "created": base.get("created") or time.time(),
               "schedule": schedule}
        if not existing or existing.get("schedule") != schedule or not existing.get("next_run"):
            out["next_run"] = next_run(schedule, time.time())
        return out

    # ---- the page's API ----------------------------------------------------------------------------------------- #
    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            data = json.loads(json.dumps(self._data))
        for a in data["automations"]:
            a["running"] = a.get("id") in self._running
        data["node"] = bool(shutil.which("node"))
        data["now"] = time.time()
        return data

    def post(self, data: dict[str, Any]) -> dict[str, Any]:
        action = str(data.get("action") or "")
        if action == "save":
            raw = data.get("item") if isinstance(data.get("item"), dict) else {}
            item_id = str(raw.get("id") or "")
            with self.lock:
                idx = self._index(item_id) if item_id else None
                existing = self._data["automations"][idx] if idx is not None else None
                cleaned = self._clean(raw, existing)
                if idx is None:
                    self._data["automations"].append(cleaned)
                else:
                    self._data["automations"][idx] = cleaned
                self._save()
            return self.snapshot()
        if action in ("delete", "toggle", "run"):
            item_id = str(data.get("id") or "")
            with self.lock:
                idx = self._index(item_id)
                if idx is None:
                    raise ValueError("That automation no longer exists.")
                item = self._data["automations"][idx]
                if action == "delete":
                    self._data["automations"].pop(idx)
                    self._save()
                    return self.snapshot()
                if action == "toggle":
                    item["enabled"] = bool(data.get("enabled"))
                    if item["enabled"]:
                        item["next_run"] = next_run(str(item.get("schedule") or ""), time.time())
                    self._save()
                    return self.snapshot()
            result = self._run_item(item_id, "manual", None)
            return {"result": result, "snapshot": self.snapshot()}
        raise ValueError("Unknown action.")

    # ---- running ------------------------------------------------------------------------------------------------ #
    def _run_item(self, item_id: str, trigger: str, event: dict[str, Any] | None) -> dict[str, Any]:
        with self.lock:
            idx = self._index(item_id)
            if idx is None:
                raise ValueError("That automation no longer exists.")
            if item_id in self._running:
                raise ValueError("That automation is already running.")
            self._running.add(item_id)
            item = json.loads(json.dumps(self._data["automations"][idx]))
        try:
            payload = dict(event or {})
            payload.setdefault("trigger", trigger)
            payload.setdefault("time", time.time())
            payload.setdefault("iso", datetime.now().astimezone().isoformat(timespec="seconds"))
            payload.setdefault("automation", {"id": item.get("id"), "name": item.get("name")})
            started = time.time()
            run = _run_js(str(item.get("code") or ""), payload, int(item.get("timeout_s") or 30))
            duration_ms = int((time.time() - started) * 1000)
            ok = run["exit_code"] == 0 and not run["timed_out"]
            with self.lock:
                idx = self._index(item_id)
                if idx is not None:
                    stored = self._data["automations"][idx]
                    stored["last_run"] = started
                    stored["last_duration_ms"] = duration_ms
                    stored["last_status"] = "ok" if ok else "error"
                    stored["last_exit"] = run["exit_code"]
                    stored["last_stdout"] = run["stdout"][-MAX_OUTPUT:]
                    stored["last_stderr"] = run["stderr"][-MAX_OUTPUT:]
                    stored["last_trigger"] = trigger
                    self._save()
            return {"ok": ok, "exit_code": run["exit_code"], "timed_out": run["timed_out"],
                    "stdout": run["stdout"], "stderr": run["stderr"], "duration_ms": duration_ms}
        finally:
            with self.lock:
                self._running.discard(item_id)

    def _loop(self) -> None:
        time.sleep(0.2)
        while True:
            try:
                self._tick()
            except Exception:  # noqa: BLE001 - the scheduler keeps running
                pass
            time.sleep(POLL_S)

    def _tick(self) -> None:
        now = time.time()
        due: list[str] = []
        with self.lock:
            changed = False
            for a in self._data["automations"]:
                if not a.get("enabled"):
                    continue
                nr = a.get("next_run")
                if not isinstance(nr, (int, float)):
                    try:
                        a["next_run"] = next_run(str(a.get("schedule") or ""), now)
                    except ValueError as exc:
                        a["enabled"] = False
                        a["last_status"] = "error"
                        a["last_stderr"] = str(exc)
                    changed = True
                    continue
                if now >= nr:
                    try:
                        a["next_run"] = next_run(str(a.get("schedule") or ""), max(now, nr))
                    except ValueError as exc:
                        a["enabled"] = False
                        a["last_status"] = "error"
                        a["last_stderr"] = str(exc)
                    changed = True
                    if a.get("id") not in self._running:
                        due.append(str(a.get("id")))
            if changed:
                self._save()
        for item_id in due:
            threading.Thread(target=self._quiet_run, args=(item_id,), daemon=True).start()

    def _quiet_run(self, item_id: str) -> None:
        try:
            self._run_item(item_id, "schedule", None)
        except Exception:  # noqa: BLE001
            pass
