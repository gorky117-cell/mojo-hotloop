#!/usr/bin/env python3
"""Permanent historical unfamiliar-workload execution framework.

Discovers and executes frozen holdout cohorts (pytest-resident `test_alpha*_unfamiliar.py`
plus external cohort scripts such as `a51..a56` when provided via `--extra-dir`) and writes
a machine-readable manifest distinguishing: preserved, executed, correct, native,
intentional_fallback, unsupported, and missing_evidence.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import subprocess
import sys
from typing import Any

REPO = pathlib.Path(__file__).resolve().parent.parent


def _sha16(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def run_manifest(output_path: pathlib.Path, extra_dir: pathlib.Path | None = None, run_extra: bool = False) -> dict[str, Any]:
    py = sys.executable
    commit = subprocess.check_output(["git", "-C", str(REPO), "rev-parse", "HEAD"], text=True).strip()
    tests_dir = REPO / "tests"
    pytest_files = sorted(tests_dir.glob("test_alpha*_unfamiliar.py"))
    manifest: dict[str, Any] = {
        "verification_commit": commit,
        "pytest_unfamiliar_files": [],
        "extra_cohorts": {},
        "rows": [],
    }
    for tf in pytest_files:
        manifest["pytest_unfamiliar_files"].append({
            "file": str(tf.relative_to(REPO)),
            "source_sha256_16": _sha16(tf),
        })
    if extra_dir is not None and extra_dir.is_dir():
        out_dir = output_path.parent / "b1_rerun"
        out_dir.mkdir(parents=True, exist_ok=True)
        import os
        ledger_base = os.environ.get("HOTLOOP_LEDGER_ROOT", str(extra_dir.parent))
        for cohort, script_name, old_ledger, json_name in [
            ("alpha51", "a51_phase_i_holdouts.py", f"{ledger_base}/alpha51", "phase_i_holdouts51.json"),
            ("alpha52", "a52_phase_h_holdouts.py", f"{ledger_base}/alpha52", "phase_h_holdouts52.json"),
            ("alpha53", "a53_phase_i_holdouts.py", f"{ledger_base}/alpha53", "phase_i_holdouts53.json"),
            ("alpha54", "a54_phase_l_holdouts.py", f"{ledger_base}/alpha54", "phase_l_holdouts54.json"),
            ("alpha55", "a55_phase_l_holdouts.py", f"{ledger_base}/alpha55", "phase_l_holdouts55.json"),
            ("alpha56", "a56_phase_l_holdouts.py", f"{ledger_base}/alpha56", "phase_l_holdouts56.json"),
        ]:
            sp = extra_dir / script_name
            if not sp.is_file():
                manifest["extra_cohorts"][cohort] = {"status": "missing_evidence", "script": script_name}
                continue
            sha = _sha16(sp)
            if not run_extra:
                manifest["extra_cohorts"][cohort] = {"status": "preserved", "script": script_name, "source_sha256_16": sha}
                continue
            raw = sp.read_text(encoding="utf-8")
            patched = raw.replace(old_ledger, str(out_dir))
            tmp_sp = out_dir / f"_exec_{cohort}.py"
            tmp_sp.write_text(patched, encoding="utf-8")
            r = subprocess.run([py, "-u", str(tmp_sp)], cwd=str(REPO), capture_output=True, text=True)
            out_j = out_dir / json_name
            if r.returncode != 0 or not out_j.is_file():
                manifest["extra_cohorts"][cohort] = {
                    "status": "failed",
                    "rc": r.returncode,
                    "script": script_name,
                    "source_sha256_16": sha,
                    "err_tail": (r.stderr or r.stdout)[-400:],
                }
                continue
            data = json.loads(out_j.read_text(encoding="utf-8"))
            rows = data.get("rows", [])
            ok_n = sum(1 for row in rows if row.get("correct") or row.get("ok"))
            nat_n = sum(1 for row in rows if row.get("backend") == "native")
            fb_n = sum(1 for row in rows if str(row.get("backend", "")).startswith("python_fallback"))
            manifest["extra_cohorts"][cohort] = {
                "status": "executed",
                "script": script_name,
                "source_sha256_16": sha,
                "count": len(rows),
                "correct": ok_n,
                "native": nat_n,
                "intentional_fallback": fb_n,
                "build_s": data.get("build_s"),
            }
            for row in rows:
                be = str(row.get("backend", ""))
                ok = bool(row.get("correct") or row.get("ok"))
                st = (
                    "correct_native" if (ok and be == "native")
                    else "correct_intentional_fallback" if (ok and be.startswith("python_fallback"))
                    else "mismatch" if not ok
                    else "other"
                )
                manifest["rows"].append({
                    "id": row.get("name") or row.get("fn"),
                    "cohort": cohort,
                    "source_sha256_16": sha,
                    "backend": be,
                    "correct": ok,
                    "hl_us": row.get("hl_us"),
                    "py_us": row.get("py_us"),
                    "speedup_x": row.get("speedup_x"),
                    "verification_commit": commit,
                    "status": st,
                })
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output", required=True, type=pathlib.Path)
    ap.add_argument("--extra-dir", type=pathlib.Path, default=None)
    ap.add_argument("--run-extra", action="store_true")
    args = ap.parse_args()
    m = run_manifest(args.output, args.extra_dir, args.run_extra)
    print(f"Wrote historical manifest to {args.output} ({len(m['pytest_unfamiliar_files'])} pytest files, {len(m['rows'])} extra rows executed)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
