"""HTTP hooks (httphook) for the local web UI: run JavaScript on incoming HTTP requests.

State lives in $FREEHAND_HOME/httphook.json: {"httphooks": [...]}.
A request to /httphook/<slug> runs the HTTP hook's script with Node.js. The request is available to the script as the
global `event` (and its alias `payload`).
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
from datetime import datetime
from pathlib import Path
from typing import Any

from freehand import session

SLUG_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")
MAX_OUTPUT = 20000
MAX_BODY = 1_000_000


class HTTPHookNotFound(Exception):
    """No HTTP hook has that slug."""


class HTTPHookError(Exception):
    """The HTTP hook exists but refuses this request."""


def _home() -> Path:
    return session.sessions_dir().parent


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


class HTTPHooks:
    """Owns httphook.json and runs HTTP hook scripts for incoming requests."""

    def __init__(self, hub: Any) -> None:
        self.hub = hub
        self.path = _home() / "httphook.json"
        self.lock = threading.RLock()
        self._running: set[str] = set()
        self._data = self._load()

    # ---- storage ------------------------------------------------------------------------------------------------ #
    def _load(self) -> dict[str, Any]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        if not isinstance(raw, dict):
            raw = {}
        return {"httphooks": [x for x in (raw.get("httphooks") or []) if isinstance(x, dict)]}

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(self._data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def _index(self, item_id: str) -> int | None:
        for i, item in enumerate(self._data["httphooks"]):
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
        slug = str(raw.get("slug", base.get("slug", "")) or "").strip()
        if not slug:
            slug = "wh_" + secrets.token_hex(4)
        if not SLUG_RE.fullmatch(slug):
            raise ValueError("Hook path must be 1-64 characters of letters, digits, _ and -.")
        method = str(raw.get("method", base.get("method", "POST")) or "POST").upper()
        if method not in ("POST", "GET", "ANY"):
            raise ValueError("Hook method must be POST, GET or ANY.")
        return {**base, "name": name or "HTTP Hook", "code": code, "enabled": enabled, "timeout_s": timeout,
                "slug": slug, "method": method,
                "id": base.get("id") or secrets.token_hex(4), "created": base.get("created") or time.time()}

    # ---- the page's API ----------------------------------------------------------------------------------------- #
    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            data = json.loads(json.dumps(self._data))
        for h in data["httphooks"]:
            h["running"] = h.get("id") in self._running
            h["url_path"] = "/httphook/" + str(h.get("slug", ""))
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
                existing = self._data["httphooks"][idx] if idx is not None else None
                cleaned = self._clean(raw, existing)
                if any(x is not existing and x.get("slug") == cleaned["slug"] for x in self._data["httphooks"]):
                    raise ValueError(f"An HTTP hook already uses /httphook/{cleaned['slug']}.")
                if idx is None:
                    self._data["httphooks"].append(cleaned)
                else:
                    self._data["httphooks"][idx] = cleaned
                self._save()
            return self.snapshot()
        if action in ("delete", "toggle", "run"):
            item_id = str(data.get("id") or "")
            with self.lock:
                idx = self._index(item_id)
                if idx is None:
                    raise ValueError("That HTTP hook no longer exists.")
                item = self._data["httphooks"][idx]
                if action == "delete":
                    self._data["httphooks"].pop(idx)
                    self._save()
                    return self.snapshot()
                if action == "toggle":
                    item["enabled"] = bool(data.get("enabled"))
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
                raise ValueError("That HTTP hook no longer exists.")
            if item_id in self._running:
                raise ValueError("That HTTP hook is already running.")
            self._running.add(item_id)
            item = json.loads(json.dumps(self._data["httphooks"][idx]))
        try:
            payload = dict(event or {})
            payload.setdefault("trigger", trigger)
            payload.setdefault("time", time.time())
            payload.setdefault("iso", datetime.now().astimezone().isoformat(timespec="seconds"))
            payload.setdefault("httphook", {"id": item.get("id"), "name": item.get("name"), "slug": item.get("slug")})
            started = time.time()
            run = _run_js(str(item.get("code") or ""), payload, int(item.get("timeout_s") or 30))
            duration_ms = int((time.time() - started) * 1000)
            ok = run["exit_code"] == 0 and not run["timed_out"]
            with self.lock:
                idx = self._index(item_id)
                if idx is not None:
                    stored = self._data["httphooks"][idx]
                    stored["last_run"] = started
                    stored["last_duration_ms"] = duration_ms
                    stored["last_status"] = "ok" if ok else "error"
                    stored["last_exit"] = run["exit_code"]
                    stored["last_stdout"] = run["stdout"][-MAX_OUTPUT:]
                    stored["last_stderr"] = run["stderr"][-MAX_OUTPUT:]
                    stored["last_trigger"] = str(payload.get("method") or trigger)
                    self._save()
            return {"ok": ok, "exit_code": run["exit_code"], "timed_out": run["timed_out"],
                    "stdout": run["stdout"], "stderr": run["stderr"], "duration_ms": duration_ms}
        finally:
            with self.lock:
                self._running.discard(item_id)

    def handle_httphook(self, path: str, method: str, query: dict[str, str], headers: dict[str, Any],
                    raw_body: bytes, remote: str = "") -> dict[str, Any]:
        slug = path[len("/httphook/"):].strip("/") if path.startswith("/httphook/") else ""
        if not slug or "/" in slug:
            raise HTTPHookNotFound("No such HTTP hook.")
        with self.lock:
            item = next((h for h in self._data["httphooks"] if h.get("slug") == slug), None)
            if item is None:
                raise HTTPHookNotFound("No such HTTP hook.")
            if not item.get("enabled"):
                raise HTTPHookError("This HTTP hook is disabled.")
            allowed = str(item.get("method") or "POST").upper()
            if allowed != "ANY" and allowed != method.upper():
                raise HTTPHookError(f"This HTTP hook only accepts {allowed}.")
            item_id = str(item.get("id") or "")
            name = str(item.get("name") or "")
        text = raw_body.decode("utf-8", errors="replace") if isinstance(raw_body, (bytes, bytearray)) else str(raw_body or "")
        text = text[:MAX_BODY]
        body: Any = text
        if text.strip():
            try:
                body = json.loads(text)
            except ValueError:
                pass
        event = {"trigger": "httphook", "method": method.upper(), "path": path, "query": query,
                 "headers": {str(k).lower(): str(v) for k, v in (headers or {}).items()},
                 "body": body, "raw_body": text, "remote": remote}
        try:
            result = self._run_item(item_id, method.lower(), event)
        except ValueError as exc:
            raise HTTPHookError(str(exc)) from None
        return {"ok": result["ok"], "httphook": name, **result}
