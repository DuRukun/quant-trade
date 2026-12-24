"""CLI: 0 success, 1 configuration/provider/I/O error, 2 usage, 3 data refusal."""
import argparse
from datetime import date, datetime, timezone
import json
import sys
from pathlib import Path
from . import __version__
from .config import DEFAULT, describe, load
from .data import download
from .market import ALL_CATALOG, EQUITY_CATALOG, download_etf, load_snapshot, import_csv
from .report import render_run
from .research import compare, sweep, chronological, robustness
from .util import write_json
from .validation import prepare, Refusal
from .workflow import provenance, run


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m quanttrade")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("download", "update", "status"):
        p = commands.add_parser(name)
        symbols = ("VIX", "VXN", "SPY", "QQQ", *EQUITY_CATALOG, "ALL", "EQUITIES")
        p.add_argument("symbol", choices=(*symbols, "VIX3M") if name == "status" else symbols)
    p = commands.add_parser("init-config")
    p.add_argument("path", type=Path)
    p = commands.add_parser("import-data")
    p.add_argument("symbol", choices=(*ALL_CATALOG, "VIX", "VXN", "VIX3M"))
    p.add_argument("--csv", type=Path, required=True)
    p.add_argument("--metadata", type=Path, required=True)
    p = commands.add_parser("describe")
    p.add_argument("--config", default="examples/daily.json")
    p = commands.add_parser("serve", help="start the local research web UI")
    p.add_argument("--port", type=int, help="fixed port; otherwise reuse this version or select an available local port")
    p.add_argument("--project-dir", type=Path, default=Path.cwd())
    p.add_argument("--outputs-dir", type=Path)
    p.add_argument("--workspace-dir", type=Path)
    p.add_argument("--open-browser", action="store_true", help="open the local UI in your default browser")
    for name in ("validate", "backtest", "diagnostic", "sweep", "optimize", "evaluate", "walk-forward", "robustness"):
        p = commands.add_parser(name)
        p.add_argument("--config", default="examples/daily.json")
        p.add_argument("--output", type=Path, required=True)
        if name in ("sweep", "optimize", "evaluate", "walk-forward", "robustness"):
            p.add_argument("--spec", type=Path, required=True)
    p = commands.add_parser("compare")
    p.add_argument("--configs", nargs="+", required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--diagnostic", action="store_true", help="compare local snapshots for software diagnostics only")
    p = commands.add_parser("report")
    p.add_argument("--run", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p = commands.add_parser("replay")
    p.add_argument("--run", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "serve":
            if args.port is not None and not 0 <= args.port <= 65535:
                raise ValueError("port must be between 0 and 65535 (0 selects an available port)")
            from .webserver import serve
            project = args.project_dir.resolve()
            data = args.data_dir if args.data_dir.is_absolute() else project / args.data_dir
            serve(project, data, args.outputs_dir, args.workspace_dir, args.port, open_browser=args.open_browser)
            return 0
        if args.command in ("download", "update", "status"):
            if args.symbol == "ALL":
                symbols = ["VIX", "VXN", "SPY", "QQQ"]
            elif args.symbol == "EQUITIES":
                symbols = list(EQUITY_CATALOG)
            else:
                symbols = [args.symbol]
            for symbol in symbols:
                cached = None
                try:
                    _, cached = load_snapshot(args.data_dir, symbol)
                except ValueError:
                    if args.command == "status":
                        raise
                if args.command == "status":
                    age = (date.today() - date.fromisoformat(cached["last_date"])).days
                    print(json.dumps({**cached, "calendar_days_since_latest": age, "update_check_due": age >= 7,
                                      "update_reminder": "Check for updates before new research; old snapshots remain valid for complete historical intervals. Seven calendar days is a reminder convention, not a missing-bar test."}, indent=2))
                    continue
                recent = cached and (datetime.now(timezone.utc) - datetime.fromisoformat(cached["retrieved_utc"])).total_seconds() < 86400
                if args.command == "download" and recent:
                    print(json.dumps({"symbol": symbol, "cache": "verified snapshot less than 24 hours old; use update for an explicit refresh", "snapshot": cached["raw_sha256"]}))
                else:
                    result = download(symbol, args.data_dir) if symbol in ("VIX", "VXN") else download_etf(symbol, args.data_dir)
                    print(json.dumps({"symbol": symbol, "first_date": result["first_date"], "last_date": result["last_date"], "snapshot": result["raw_sha256"]}))
            return 0
        if args.command == "init-config":
            if args.path.exists():
                raise ValueError(f"file exists: {args.path}")
            write_json(args.path, DEFAULT)
        elif args.command == "import-data":
            result = import_csv(args.symbol, args.data_dir, args.csv, read(args.metadata))
            print(f"Imported {args.symbol}: {result['raw_sha256']}. Run-specific validation is still required.")
        elif args.command == "describe":
            print(describe(load(args.config)))
        elif args.command == "validate":
            result = prepare(load(args.config), args.data_dir)["validation"]
            if args.output.exists():
                raise ValueError("validation output already exists")
            write_json(args.output, result)
            print(f"Passed defined validation checks. Report: {args.output}")
        elif args.command in ("backtest", "diagnostic"):
            mode = "diagnostic" if args.command == "diagnostic" else "research"
            result = run(load(args.config), args.data_dir, args.output, run_mode=mode)
            print(f"Completed {'DIAGNOSTIC ONLY (not accepted research)' if mode == 'diagnostic' else 'daily research'}; report: {args.output / 'report.html'}; result hash: {result['provenance']['result_sha256']}")
        elif args.command == "compare":
            compare([load(path) for path in args.configs], args.data_dir, args.output,
                    run_mode="diagnostic" if args.diagnostic else "research")
            print(f"{'DIAGNOSTIC ONLY comparison' if args.diagnostic else 'Comparison'}: {args.output / 'report.html'}")
        elif args.command in ("sweep", "optimize", "evaluate", "walk-forward", "robustness"):
            config, spec = load(args.config), read(args.spec)
            progress = lambda message: print(message, file=sys.stderr, flush=True)
            if args.command == "sweep":
                sweep(config, args.data_dir, args.output, spec, progress)
            elif args.command == "robustness":
                robustness(config, args.data_dir, args.output, spec, progress)
            else:
                if args.command in ("optimize", "evaluate") and len(spec.get("folds", [])) != 1:
                    raise ValueError("optimize/evaluate require one train/test fold; use walk-forward for multiple folds")
                if args.command == "evaluate" and any(len(v) != 1 for v in spec.get("grid", {}).values()):
                    raise ValueError("evaluate uses one preselected parameter configuration; use optimize for training-only grid selection")
                chronological(config, args.data_dir, args.output, spec, progress)
            print(f"Research report: {args.output / 'report.html'}")
        elif args.command == "report":
            if args.output.exists():
                raise ValueError("report output already exists")
            args.output.parent.mkdir(parents=True, exist_ok=True)
            render_run(read(args.run / "results.json"), args.output)
            print(f"Report generated: {args.output}")
        elif args.command == "replay":
            original = read(args.run / "results.json")
            current, _ = provenance()
            if current["source_sha256"] != original["provenance"]["source_sha256"] or current["dependencies"] != original["provenance"]["dependencies"] or current["python"] != original["provenance"]["python"]:
                raise ValueError("source, Python or dependencies differ; use archived source and recorded runtime versions before replay")
            for symbol, expected in original["provenance"]["data"].items():
                _, actual = load_snapshot(args.data_dir, symbol, expected["raw_sha256"])
                if actual != expected:
                    raise ValueError(f"recorded data manifest differs for {symbol}")
            result = run(original["configuration"], args.data_dir, args.output, run_mode=original.get("run_mode", "research"))
            if result["provenance"]["result_sha256"] != original["provenance"]["result_sha256"]:
                raise ValueError("deterministic replay differs; investigate outputs")
            print("Replay matched the recorded result hash.")
        return 0
    except Refusal as exc:
        if hasattr(args, "output"):
            path = args.output if args.command == "validate" else args.output / "validation.json"
            if not path.exists():
                write_json(path, exc.report)
        print(f"refused: {exc}", file=sys.stderr)
        return 3
    except (ValueError, OSError, KeyError, TypeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
