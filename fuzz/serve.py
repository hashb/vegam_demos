#!/usr/bin/env python3
"""Zero-dependency local HTTP server for the vegam fuzz dashboard with on-demand case loading."""

from __future__ import annotations

import argparse
import functools
import json
import sys
import threading
from collections import OrderedDict
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

_SCRIPT_DIR = Path(__file__).resolve().parent
_ROOT_DIR = _SCRIPT_DIR.parent
if str(_ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(_ROOT_DIR))

from fuzz.run_case import (  # noqa: E402
    DATASETS,
    cpp_binary_path,
    load_dataset_index,
    parse_case_ref,
    run_case_specimen,
)

_CACHE_MAX = 256
_CACHE: OrderedDict[tuple[str, bool, str, str, int], dict[str, Any]] = OrderedDict()
_CACHE_LOCK = threading.Lock()

_FAILURES: dict[str, list[dict[str, Any]]] = {}
_FAILURES_LOCK = threading.Lock()


def _py_available() -> bool:
    try:
        import vegam  # noqa: F401
        return True
    except Exception:
        return False


def _load_failures(dataset: str) -> list[dict[str, Any]]:
    with _FAILURES_LOCK:
        cached = _FAILURES.get(dataset)
        if cached is not None:
            return cached

        index = load_dataset_index(dataset)
        ds_dir: Path = index["dir"]
        engine = index["engine"]
        by_id = index["by_id"]
        items: list[dict[str, Any]] = []

        if dataset.startswith("extended-1m"):
            log_path = ds_dir / "failures.jsonl"
            filter_all = False
        else:
            log_path = ds_dir / "trials.jsonl"
            filter_all = True

        if log_path.exists():
            with log_path.open("r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    outcome = rec.get("outcome", "")
                    if filter_all and outcome in ("PASS", "EXPECTED_REJECT"):
                        continue
                    fam_id = str(rec.get("family") or "")
                    seed = int(rec.get("seed") or 0)
                    fam = by_id.get(fam_id)
                    fam_idx: int | None = None
                    glob_idx: int | None = None
                    if fam and fam["seed_start"] <= seed < fam["seed_end"]:
                        fam_idx = seed - fam["seed_start"]
                        glob_idx = fam["global_start"] + fam_idx
                    items.append({
                        "case_id": f"{engine}:{fam_id}:{seed}",
                        "id": f"{fam_id}:{seed}",
                        "family": fam_id,
                        "seed": seed,
                        "family_index": fam_idx,
                        "global_index": glob_idx,
                        "outcome": outcome,
                        "status": rec.get("status", ""),
                        "algorithm": rec.get("algorithm", ""),
                        "dof": rec.get("dof"),
                        "n_waypoints": rec.get("n_waypoints"),
                        "solve_ms": rec.get("solve_ms"),
                        "v_ratio": rec.get("v_ratio"),
                        "a_ratio": rec.get("a_ratio"),
                        "j_ratio": rec.get("j_ratio"),
                        "fd_v_ratio": rec.get("fd_v_ratio"),
                        "fd_a_ratio": rec.get("fd_a_ratio"),
                        "failed_checks": rec.get("failed_checks") or [],
                        "message": rec.get("message") or "",
                    })

        _FAILURES[dataset] = items
        return items


def _get_cached_case(ref_info: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    cfg = DATASETS.get(ref_info.get("dataset") or "", {})
    strict = bool(ref_info.get("strict", cfg.get("strict", False)))
    key = (ref_info["engine"], strict, cfg.get("planner", "mixed"), ref_info["family"], int(ref_info["seed"]))
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
        if hit is not None:
            _CACHE.move_to_end(key)
            return hit, True

    sp = run_case_specimen(ref_info)
    with _CACHE_LOCK:
        _CACHE[key] = sp
        _CACHE.move_to_end(key)
        while len(_CACHE) > _CACHE_MAX:
            _CACHE.popitem(last=False)
    return sp, False


class FuzzHTTPRequestHandler(SimpleHTTPRequestHandler):
    def _send_json(self, code: int, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload).encode("utf-8")
        try:
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _handle_health(self) -> None:
        datasets_out: dict[str, Any] = {}
        for name in DATASETS:
            try:
                idx = load_dataset_index(name)
                fails = _load_failures(name)
                datasets_out[name] = {
                    "total_cases": idx["total_cases"],
                    "engine": idx["engine"],
                    "base_seed": idx["base_seed"],
                    "stride": idx["stride"],
                    "failures_indexed": len(fails),
                }
            except Exception as exc:
                datasets_out[name] = {"error": str(exc)}
        self._send_json(200, {
            "ok": True,
            "cpp_binary": cpp_binary_path().exists(),
            "py_available": _py_available(),
            "datasets": datasets_out,
        })

    def _handle_case(self, qs: dict[str, list[str]]) -> None:
        raw_id = (qs.get("id") or [""])[0]
        dataset = (qs.get("dataset") or ["extended-1m"])[0]
        try:
            ref = parse_case_ref(raw_id, dataset=dataset)
        except ValueError as exc:
            self._send_json(400, {"error": str(exc)})
            return

        try:
            sp, cached = _get_cached_case(ref)
        except FileNotFoundError as exc:
            self._send_json(503, {"error": str(exc)})
            return
        except ValueError as exc:
            self._send_json(400, {"error": str(exc)})
            return
        except Exception as exc:
            self._send_json(500, {"error": str(exc)})
            return

        payload = dict(sp)
        payload["cached"] = cached
        self._send_json(200, payload)

    def _handle_failures(self, qs: dict[str, list[str]]) -> None:
        dataset = (qs.get("dataset") or ["extended-1m"])[0]
        if dataset not in DATASETS:
            self._send_json(400, {"error": f"Unknown dataset '{dataset}'."})
            return
        family = (qs.get("family") or [""])[0].strip()
        outcome = (qs.get("outcome") or [""])[0].strip()
        try:
            offset = max(0, int((qs.get("offset") or ["0"])[0]))
            limit = max(1, min(200, int((qs.get("limit") or ["50"])[0])))
        except ValueError:
            self._send_json(400, {"error": "offset and limit must be integers."})
            return

        try:
            all_items = _load_failures(dataset)
        except Exception as exc:
            self._send_json(500, {"error": str(exc)})
            return

        fams_present = sorted({it["family"] for it in all_items})
        filtered = [
            it for it in all_items
            if (not family or it["family"] == family)
            and (not outcome or it["outcome"] == outcome)
        ]
        page = filtered[offset:offset + limit]
        self._send_json(200, {
            "dataset": dataset,
            "total": len(filtered),
            "total_all": len(all_items),
            "offset": offset,
            "limit": limit,
            "families": fams_present,
            "items": page,
        })

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/fuzz/health":
            self._handle_health()
            return
        if parsed.path == "/api/fuzz/case":
            self._handle_case(parse_qs(parsed.query))
            return
        if parsed.path == "/api/fuzz/failures":
            self._handle_failures(parse_qs(parsed.query))
            return
        super().do_GET()


def main() -> int:
    parser = argparse.ArgumentParser(description="Serve vegam_demos with on-demand fuzz case inspection APIs.")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1).")
    parser.add_argument("--port", type=int, default=8000, help="Bind port (default: 8000).")
    parser.add_argument("--dir", default=str(_ROOT_DIR), help="Static root directory (default: vegam_demos root).")
    args = parser.parse_args()

    serve_dir = str(Path(args.dir).resolve())
    handler = functools.partial(FuzzHTTPRequestHandler, directory=serve_dir)
    server = ThreadingHTTPServer((args.host, args.port), handler)
    print(f"Serving {serve_dir} at http://{args.host}:{args.port}/fuzz/ (on-demand case API enabled)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
