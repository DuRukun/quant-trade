"""Loopback-only local research UI using the same offline workflow APIs as the CLI."""
from copy import deepcopy
from datetime import date, datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
import base64
import json
import mimetypes
import secrets
import threading
import uuid
import errno
import os
import socket
from urllib.request import urlopen

from . import __version__
from .config import DEFAULT, composite_example, describe, validate
from .market import EQUITY_CATALOG, load_snapshot
from .permissions import research_authorization
from .research import compare, sweep, chronological, robustness
from .util import canonical, write_json
from .validation import prepare, Refusal
from .workflow import run
from .preview import PreviewCache
from .stocks import stock_test, stock_window

WEB = Path(__file__).parent / "web"
ACTIONS = {"validate", "backtest", "diagnostic", "compare", "sweep", "optimize", "evaluate", "walk-forward", "robustness"}
API_VERSION = 11


class LocalHTTPServer(ThreadingHTTPServer):
    # Windows SO_REUSEADDR can permit two listeners on the same address, routing
    # clients to a stale process. Each UI instance must own its port exclusively.
    allow_reuse_address = False

    def server_bind(self):
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def now():
    return datetime.now(timezone.utc).isoformat()


def identifier(path):
    return base64.urlsafe_b64encode(path.as_posix().encode()).decode().rstrip("=")


def within(root, relative):
    target = (root / relative).resolve()
    if not target.is_relative_to(root.resolve()):
        raise ValueError("path is outside the local workspace")
    return target


def saved_configuration(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("saved configuration does not exist")
    item = json.loads(path.read_text(encoding="utf-8"))
    return {"id": path.stem, "title": item["title"], "configuration": validate(item["configuration"]),
            "source": "Saved locally", "saved_utc": item["saved_utc"]}


def saved_configurations(folder):
    values = []
    for path in sorted(folder.glob("*.json"), reverse=True):
        try:
            values.append(saved_configuration(path))
        except (ValueError, OSError, TypeError, KeyError):
            continue
    return values


class Studio:
    def __init__(self, project, data=None, outputs=None, workspace=None):
        self.project = Path(project).resolve()
        self.data = Path(data or self.project / "data").resolve()
        self.outputs = Path(outputs or self.project / "outputs").resolve()
        self.workspace = Path(workspace or self.project / "workspace").resolve()
        self.token = secrets.token_urlsafe(32)
        self.lock = threading.Lock()
        self.jobs = {}
        self.active = None
        self.history_cache = {}
        self.preview_cache = PreviewCache()
        self.preview_busy = False

    def preview(self, configuration, *, stock=False):
        with self.lock:
            if self.active or self.preview_busy:
                raise RuntimeError("another local calculation is in progress; preview can retry shortly")
            self.preview_busy = True
        try:
            if stock:
                return stock_test(self.data, configuration)
            return self.preview_cache.calculate(configuration, self.data)
        finally:
            with self.lock:
                self.preview_busy = False

    def health(self):
        return {"version": __version__, "api_version": API_VERSION, "project": str(self.project),
                "data_dir": str(self.data), "outputs_dir": str(self.outputs), "workspace_dir": str(self.workspace)}

    def configurations(self):
        values = [{"id": "default", "title": "Volatility · SPY + QQQ", "configuration": deepcopy(DEFAULT), "source": "Illustrative example"}]
        buy = deepcopy(DEFAULT)
        buy["strategy"] = "buy_hold"
        values.append({"id": "buy-hold", "title": "Buy and hold · SPY + QQQ", "configuration": buy, "source": "Illustrative example"})
        values.append({"id": "composite", "title": "Composite signals · SPY + QQQ", "configuration": composite_example(), "source": "Development example"})
        return values + saved_configurations(within(self.workspace, "configs"))

    def configuration_trash(self):
        return [{"id": item["id"], "title": item["title"]}
                for item in saved_configurations(within(self.workspace, "trash/configurations"))]

    def move_configuration(self, key, *, restore=False):
        if not isinstance(key, str) or len(key) != 32 or any(ch not in "0123456789abcdef" for ch in key):
            raise ValueError("select a saved configuration")
        with self.lock:
            folders = within(self.workspace, "configs"), within(self.workspace, "trash/configurations")
            source_dir, destination_dir = folders[::-1] if restore else folders
            source = source_dir / f"{key}.json"
            destination = destination_dir / source.name
            item = saved_configuration(source)
            if destination.exists() or destination.is_symlink():
                raise ValueError("a configuration already exists at the destination")
            destination_dir.mkdir(parents=True, exist_ok=True)
            source.rename(destination)
            return item

    def save(self, title, configuration):
        if not isinstance(title, str) or not 1 <= len(title.strip()) <= 80:
            raise ValueError("give the configuration a name between 1 and 80 characters")
        config = validate(configuration)
        name = uuid.uuid4().hex
        item = {"title": title.strip(), "configuration": config, "saved_utc": now()}
        with self.lock:
            write_json(within(self.workspace, "configs") / f"{name}.json", item)
        return {"id": name, **item, "source": "Saved locally"}

    def data_status(self):
        result = []
        stored_equities = [
            sym for sym in EQUITY_CATALOG
            if (self.data / "manifests" / f"{sym}-latest.json").exists()
        ]
        for symbol in ("SPY", "QQQ", "VIX", "VXN", "VIX3M", *stored_equities):
            item = {"symbol": symbol, "status": "missing", "authorization": "unresolved"}
            if symbol in EQUITY_CATALOG:
                item.update(company=EQUITY_CATALOG[symbol]["name"], exchange=EQUITY_CATALOG[symbol]["primary_exchange"])
            try:
                _, meta = load_snapshot(self.data, symbol)
                item.update(status="stored", first_date=meta["first_date"], last_date=meta["last_date"],
                            rows=meta["rows"], provider=meta["provider"], snapshot=meta["raw_sha256"],
                            age_days=(date.today() - date.fromisoformat(meta["last_date"])).days)
                item["update_check_due"] = item["age_days"] >= 7
                try:
                    research_authorization(self.data, meta)
                    item["authorization"] = "documented"
                except ValueError as exc:
                    item["authorization_issue"] = str(exc)
            except (ValueError, OSError, KeyError, TypeError) as exc:
                item.update(status="unavailable", error=str(exc))
            result.append(item)
        return result

    def run_folder(self, key):
        try:
            relative = base64.b64decode(key + "=" * (-len(key) % 4), altchars=b"-_", validate=True).decode()
        except (ValueError, UnicodeError) as exc:
            raise ValueError("invalid result identifier") from exc
        folder = within(self.outputs, relative)
        if not folder.is_dir() or not any((folder / name).is_file() for name in ("results.json", "research.json", "validation.json", "job.json")):
            raise ValueError("result does not exist")
        return folder

    def diagnostic(self, folder, content=None):
        if (folder / "DATA-PERMISSION-NOT-CLEARED.txt").exists() or (folder / "DIAGNOSTIC-ONLY.txt").exists():
            return True
        if content and content.get("run_mode") == "diagnostic":
            return True
        if content and "portfolios" in content:
            return not content.get("validation", {}).get("authorizations")
        if content and "rows" in content:
            config = content.get("specification", {}).get("configuration", {})
            # Early development research artifacts predate the authorization gate.
            if any(name.startswith("research.py") for name in content.get("provenance", {}).get("source_files", {})) and not (folder / "job.json").exists():
                return any("development" in p for p in folder.parts)
            return not config and "development" in str(folder)
        return False

    def history(self):
        entries = []
        if not self.outputs.exists():
            return entries
        candidates = {}
        trash_root = within(self.workspace, "trash/studies")
        for name in ("job.json", "validation.json", "results.json", "research.json"):
            for path in self.outputs.rglob(name):
                if path.resolve().is_relative_to(self.outputs) and not path.resolve().is_relative_to(trash_root):
                    candidates[path.parent] = path
        # Bound disk work for personal use; latest 200 result folders are shown.
        paths = sorted(candidates.values(), key=lambda p: p.stat().st_mtime_ns, reverse=True)[:200]
        for path in paths:
            stamp = (path.stat().st_mtime_ns, path.stat().st_size)
            cached = self.history_cache.get(path)
            try:
                if cached and cached[0] == stamp:
                    entry = deepcopy(cached[1])
                else:
                    result = json.loads(path.read_text(encoding="utf-8"))
                    relative = path.parent.relative_to(self.outputs)
                    kind = "daily" if "portfolios" in result else "research" if "rows" in result else "job" if "action" in result else "validation"
                    entry = {"id": identifier(relative), "name": relative.as_posix(), "kind": kind,
                             "status": result.get("status", "refused" if result.get("passed") is False else "completed"),
                             "modified_utc": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(),
                             "diagnostic": self.diagnostic(path.parent, result)}
                    if kind == "daily":
                        entry.update(start=result["configuration"]["start"], end=result["configuration"]["end"],
                                     metrics=result["portfolios"][0]["metrics"])
                    elif kind == "research":
                        entry.update(title=result["kind"], experiment_count=result["experiment_count"])
                    else:
                        entry["errors"] = result.get("errors", [])
                    self.history_cache[path] = stamp, deepcopy(entry)
                entries.append(entry)
            except (ValueError, OSError, KeyError, TypeError):
                continue
        folders = set(candidates)
        for entry in entries:
            folder = self.run_folder(entry["id"])
            parent = next((p for p in folder.parents if p in folders and p != self.outputs), None)
            entry["parent_id"] = identifier(parent.relative_to(self.outputs)) if parent else None
            entry["deletable"] = folder != self.outputs
        return entries

    def trash(self):
        root = within(self.workspace, "trash/studies")
        result = []
        if root.exists():
            for file in root.glob("*/record.json"):
                try:
                    folder = within(root, file.parent.relative_to(root))
                    record = json.loads(within(folder, "record.json").read_text(encoding="utf-8"))
                    if (within(folder, "artifacts").is_dir() and record.get("trash_id") == folder.name
                            and all(isinstance(record.get(k), str) for k in ("name", "study_id", "deleted_utc"))):
                        result.append(record)
                except (ValueError, KeyError, OSError, TypeError):
                    continue
        return sorted(result, key=lambda r: r["deleted_utc"], reverse=True)

    def trash_studies(self, keys):
        if not isinstance(keys, list) or not 1 <= len(keys) <= 200 or not all(isinstance(k, str) for k in keys):
            raise ValueError("select between 1 and 200 study identifiers")
        with self.lock:
            if self.active:
                raise RuntimeError("wait for the active study to finish before deleting results")
            # Resolve and check every source before any directory move. Market data
            # and saved configurations are outside this operation's output scope.
            folders = sorted({self.run_folder(key) for key in keys}, key=lambda p: len(p.parts))
            if self.outputs in folders:
                raise ValueError("the output root cannot be deleted; select an individual study")
            roots = [p for p in folders if not any(parent in folders for parent in p.parents)]
            moved = []
            for source in roots:
                relative = source.relative_to(self.outputs)
                source = within(self.outputs, relative)
                trash_id = uuid.uuid4().hex
                container = within(self.workspace, f"trash/studies/{trash_id}")
                destination = within(self.workspace, f"trash/studies/{trash_id}/artifacts")
                if destination.is_relative_to(source):
                    raise ValueError("Trash cannot be inside the study being deleted; choose a separate workspace directory")
                container.mkdir(parents=True, exist_ok=False)
                record = {"trash_id": trash_id, "study_id": identifier(relative), "name": relative.as_posix(), "deleted_utc": now()}
                write_json(container / "record.json", record)
                source.rename(destination)
                moved.append(record)
            self.history_cache.clear()
            return {"moved": moved, "count": len(moved)}

    def restore_study(self, trash_id):
        if not isinstance(trash_id, str) or len(trash_id) != 32 or any(c not in "0123456789abcdef" for c in trash_id):
            raise ValueError("invalid trash identifier")
        with self.lock:
            if self.active:
                raise RuntimeError("wait for the active study to finish before restoring results")
            container = within(self.workspace, f"trash/studies/{trash_id}")
            record = json.loads(within(container, "record.json").read_text(encoding="utf-8"))
            source = within(container, "artifacts")
            destination = within(self.outputs, record["name"])
            if destination == self.outputs or not source.is_dir():
                raise ValueError("trashed study is not available")
            if destination.exists():
                raise ValueError("a study already exists at the original path; nothing was overwritten")
            if any(t["trash_id"] != trash_id and Path(record["name"]).is_relative_to(Path(t["name"])) for t in self.trash()):
                raise ValueError("restore the containing study first, then restore its child report")
            destination.parent.mkdir(parents=True, exist_ok=True)
            source.rename(destination)
            self.history_cache.clear()
            return {"restored": record["study_id"], "name": record["name"]}

    def result(self, key):
        folder = self.run_folder(key)
        path = next((within(folder, name) for name in ("results.json", "research.json", "validation.json", "job.json") if (folder / name).exists()))
        result = json.loads(path.read_text(encoding="utf-8"))
        files = [p.name for p in sorted(folder.iterdir()) if p.is_file() and p.suffix in (".json", ".csv", ".html") and p.resolve().is_relative_to(folder)]
        job_file = folder / "job.json"
        job = json.loads(job_file.read_text(encoding="utf-8")) if job_file.exists() else {}
        return {"id": key, "name": folder.relative_to(self.outputs).as_posix(), "content": result,
                "configuration": result.get("configuration") or job.get("configuration"),
                "children": [e for e in self.history() if e.get("parent_id") == key],
                "diagnostic": self.diagnostic(folder, result), "files": files}

    def specs(self):
        result = {}
        for name in ("sweep", "holdout", "evaluate", "walk-forward", "robustness"):
            path = self.project / "examples" / f"{name}.json"
            if path.exists():
                result[name] = json.loads(path.read_text(encoding="utf-8"))
        return result

    def start_job(self, body):
        if not isinstance(body, dict) or set(body) - {"action", "configuration", "specification"}:
            raise ValueError("job must contain action, configuration and optional specification")
        action = body.get("action")
        if action not in ACTIONS:
            raise ValueError("unsupported research action")
        config = validate(body.get("configuration"))
        spec = body.get("specification")
        if action in {"sweep", "optimize", "evaluate", "walk-forward", "robustness"} and spec is None:
            raise ValueError("this action needs an experiment specification")
        if action in {"sweep", "optimize", "evaluate", "walk-forward"} and not isinstance(spec, dict):
            raise ValueError("experiment specification must be a JSON object")
        if action == "robustness" and not isinstance(spec, list):
            raise ValueError("robustness specification must be a JSON array")
        with self.lock:
            if self.active or self.preview_busy:
                raise RuntimeError("a local calculation is already running; wait for it to finish")
            key = uuid.uuid4().hex
            job = {"id": key, "action": action, "status": "running", "started_utc": now(), "log": [],
                   "configuration": config, "specification": spec}
            self.jobs[key] = job
            self.active = key
        threading.Thread(target=self._work, args=(key, action, config, spec), daemon=True).start()
        return self.get_job(key)

    def get_job(self, key):
        with self.lock:
            if key not in self.jobs:
                raise ValueError("job does not exist in this server session")
            return deepcopy(self.jobs[key])

    def _work(self, key, action, config, spec):
        folder = self.outputs / f"ui-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}-{action}-{key[:8]}"
        changes = {}
        def progress(message):
            with self.lock:
                self.jobs[key]["log"].append(message)
        try:
            if action == "validate":
                validation = prepare(config, self.data)["validation"]
                write_json(folder / "validation.json", validation)
                changes.update(validation=validation)
            elif action in {"backtest", "diagnostic"}:
                run(config, self.data, folder, run_mode="diagnostic" if action == "diagnostic" else "research")
            elif action == "compare":
                other = deepcopy(config)
                other["strategy"] = "volatility" if config["strategy"] == "buy_hold" else "buy_hold"
                other["parameters"].pop("composite", None)
                compare([config, other], self.data, folder)
            elif action == "sweep":
                sweep(config, self.data, folder, spec, progress)
            elif action == "robustness":
                robustness(config, self.data, folder, spec, progress)
            else:
                if action in {"optimize", "evaluate"} and len(spec.get("folds", [])) != 1:
                    raise ValueError("holdout evaluation/optimization needs exactly one fold")
                if action == "evaluate" and any(len(v) != 1 for v in spec.get("grid", {}).values()):
                    raise ValueError("evaluation uses one preselected parameter configuration")
                chronological(config, self.data, folder, spec, progress)
            changes["status"] = "completed"
        except Refusal as exc:
            changes.update(status="refused", validation=exc.report, error=str(exc))
            write_json(folder / "validation.json", exc.report)
        except Exception as exc:
            changes.update(status="failed", error=str(exc))
        finally:
            changes.update(finished_utc=now(), result_id=identifier(folder.relative_to(self.outputs)))
            with self.lock:
                self.jobs[key].update(changes)
                snapshot = deepcopy(self.jobs[key])
            try:
                write_json(folder / "job.json", snapshot)
            except OSError as exc:
                with self.lock:
                    self.jobs[key].update(status="failed", error=f"could not persist job: {exc}")
            finally:
                with self.lock:
                    self.active = None


class Handler(BaseHTTPRequestHandler):
    server_version = "QuantTradeLocal/0.3"

    @property
    def studio(self):
        return self.server.studio

    def log_message(self, format, *args):
        pass  # Avoid logging payloads or long polling noise.

    def send(self, status, content, mime="application/json; charset=utf-8", download=None):
        if not isinstance(content, bytes):
            content = canonical(content)
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        if download:
            self.send_header("Content-Disposition", f'attachment; filename="{download}"')
        self.end_headers()
        self.wfile.write(content)

    def trusted(self):
        host = self.headers.get("Host", "")
        port = self.server.server_address[1]
        if host not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            self.send(403, {"error": "this app only accepts local requests"})
            return False
        origin = self.headers.get("Origin")
        if origin and origin != f"http://{host}":
            self.send(403, {"error": "cross-origin requests are not accepted"})
            return False
        return True

    def do_GET(self):
        if not self.trusted():
            return
        url = urlsplit(self.path)
        query = parse_qs(url.query)
        try:
            if url.path == "/":
                content = (WEB / "index.html").read_text(encoding="utf-8").replace("__API_TOKEN__", self.studio.token)
                self.send(200, content.encode(), "text/html; charset=utf-8")
            elif url.path in ("/app.js", "/style.css", "/stocks.js", "/stocks.css"):
                path = WEB / url.path[1:]
                mime = "text/javascript; charset=utf-8" if path.suffix == ".js" else "text/css; charset=utf-8"
                self.send(200, path.read_bytes(), mime)
            elif url.path == "/api/bootstrap":
                self.send(200, {"configurations": self.studio.configurations(), "data": self.studio.data_status(),
                                "history": self.studio.history(), "specifications": self.studio.specs(),
                                **self.studio.health(), "active_job": self.studio.active})
            elif url.path == "/api/health":
                self.send(200, self.studio.health())
            elif url.path == "/api/stock-window":
                self.send(200, stock_window(self.studio.data, query["symbol"][0], int(query["window"][0])))
            elif url.path == "/api/trash":
                self.send(200, self.studio.trash())
            elif url.path == "/api/configurations/trash":
                self.send(200, self.studio.configuration_trash())
            elif url.path == "/api/data":
                self.send(200, self.studio.data_status())
            elif url.path == "/api/history":
                self.send(200, self.studio.history())
            elif url.path == "/api/result":
                self.send(200, self.studio.result(query.get("id", [""])[0]))
            elif url.path == "/api/job":
                self.send(200, self.studio.get_job(query.get("id", [""])[0]))
            elif url.path == "/api/artifact":
                folder = self.studio.run_folder(query.get("id", [""])[0])
                name = query.get("file", [""])[0]
                file = within(folder, name)
                if file.parent != folder or not file.is_file() or file.suffix not in (".html", ".json", ".csv"):
                    raise ValueError("artifact is not available")
                content = file.read_bytes()
                if file.suffix == ".html" and self.studio.diagnostic(folder):
                    content = b'<aside style="padding:24px;background:#fff0c2;color:#402d00;font:18px sans-serif">DIAGNOSTIC ONLY. Source-use permissions may remain unresolved; this is not an accepted historical research result.</aside>' + content
                self.send(200, content, (mimetypes.guess_type(file.name)[0] or "application/octet-stream") + "; charset=utf-8",
                          download=file.name if file.suffix != ".html" else None)
            else:
                self.send(404, {"error": "not found"})
        except (ValueError, KeyError, OSError, TypeError) as exc:
            self.send(400, {"error": str(exc)})

    def do_POST(self):
        if not self.trusted():
            return
        if not secrets.compare_digest(self.headers.get("X-Quanttrade-Token", ""), self.studio.token):
            self.send(403, {"error": "reload this page before making changes"})
            return
        try:
            if self.headers.get_content_type() != "application/json":
                raise ValueError("request must be application/json")
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 1_000_000:
                raise ValueError("invalid request size (maximum 1 MB)")
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError("request body must be a JSON object")
            path = urlsplit(self.path).path
            if path == "/api/configurations":
                self.send(201, self.studio.save(body.get("title"), body.get("configuration")))
            elif path in ("/api/configurations/trash", "/api/configurations/restore"):
                self.send(200, self.studio.move_configuration(body.get("id"), restore=path.endswith("/restore")))
            elif path == "/api/describe":
                config = validate(body)
                self.send(200, {"configuration": config, "description": describe(config)})
            elif path == "/api/jobs":
                self.send(202, self.studio.start_job(body))
            elif path == "/api/preview":
                self.send(200, self.studio.preview(body))
            elif path == "/api/stock-test":
                self.send(200, self.studio.preview(body, stock=True))
            elif path == "/api/studies/trash":
                self.send(200, self.studio.trash_studies(body.get("ids")))
            elif path == "/api/studies/restore":
                self.send(200, self.studio.restore_study(body.get("trash_id")))
            else:
                self.send(404, {"error": "not found"})
        except Refusal as exc:
            self.send(422, {"error": "Preview refused: required data or assumptions failed validation", "validation": exc.report})
        except RuntimeError as exc:
            self.send(409, {"error": str(exc)})
        except (ValueError, KeyError, TypeError, OSError) as exc:
            self.send(400, {"error": str(exc)})


def create_server(project, data=None, outputs=None, workspace=None, port=8765):
    server = LocalHTTPServer(("127.0.0.1", port), Handler)
    server.studio = Studio(project, data, outputs, workspace)
    return server


def serve(project, data=None, outputs=None, workspace=None, port=None, *, open_browser=False):
    server = None
    if port is None:
        expected = Studio(project, data, outputs, workspace).health()
        for candidate in range(8765, 8785):
            try:
                with urlopen(f"http://127.0.0.1:{candidate}/api/health", timeout=.25) as response:
                    if json.load(response) == expected:
                        print(f"Quant Trade is already running: http://127.0.0.1:{candidate}", flush=True)
                        if open_browser:
                            import webbrowser
                            webbrowser.open(f"http://127.0.0.1:{candidate}")
                        return
            except (OSError, ValueError):
                pass
        for candidate in range(8765, 8785):
            try:
                server = create_server(project, data, outputs, workspace, candidate)
                break
            except OSError as exc:
                if exc.errno != errno.EADDRINUSE and not (os.name == "nt" and getattr(exc, "winerror", None) in (10048, 10013)):
                    raise
        if server is None:
            raise ValueError("no available UI port in 8765–8784; choose --port explicitly")
    else:
        server = create_server(project, data, outputs, workspace, port)
    with server:
        print(f"Quant Trade: http://127.0.0.1:{server.server_address[1]} (Ctrl+C to stop)", flush=True)
        if open_browser:
            import webbrowser
            webbrowser.open(f"http://127.0.0.1:{server.server_address[1]}")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
