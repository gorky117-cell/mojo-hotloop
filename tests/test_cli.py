# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Unit tests for hotloop CLI flags including --check-syntax, --dry-run, and check."""

import os
import subprocess
import sys
import tempfile
import pytest

from hotloop import __version__


def run_cli(*args):
    cmd = [sys.executable, "-m", "hotloop.cli", *args]
    return subprocess.run(cmd, capture_output=True, text=True)


def test_cli_version():
    res = run_cli("-v")
    assert res.returncode == 0
    assert __version__ in res.stdout or __version__ in res.stderr


def test_check_syntax_valid():
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
        f.write(
            "from hotloop import hotloop\n\n"
            "@hotloop\n"
            "def add_numbers(a: int, b: int) -> int:\n"
            "    return a + b\n"
        )
        tmp_path = f.name

    try:
        # Test --check-syntax
        res1 = run_cli("build", tmp_path, "--check-syntax")
        assert res1.returncode == 0
        assert "[+] Syntax check PASSED" in res1.stdout

        # Test --dry-run alias
        res2 = run_cli("build", tmp_path, "--dry-run")
        assert res2.returncode == 0
        assert "[+] Syntax check PASSED" in res2.stdout

        # Test check subcommand
        res3 = run_cli("check", tmp_path)
        assert res3.returncode == 0
        assert "[+] Syntax check PASSED" in res3.stdout
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def test_check_syntax_unsupported_ast():
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
        f.write(
            "from hotloop import hotloop\n\n"
            "@hotloop\n"
            "def generator_func(x: int) -> int:\n"
            "    yield x\n"
        )
        tmp_path = f.name

    try:
        res = run_cli("build", tmp_path, "--check-syntax")
        assert res.returncode == 1
        assert "[-] Syntax check FAILED" in res.stdout
        assert "ASTTranspileError" in res.stdout
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def test_check_syntax_missing_file():
    res = run_cli("check", "/tmp/non_existent_hotloop_test_file.py")
    assert res.returncode == 1
    assert "not found" in res.stdout or "not found" in res.stderr


def test_check_syntax_parse_error():
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
        f.write("def broken(:\n    pass\n")
        tmp_path = f.name

    try:
        res = run_cli("check", tmp_path)
        assert res.returncode == 1
        assert "[-] Syntax check FAILED" in res.stdout
        assert "SyntaxError" in res.stdout
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def test_explain_optimization_modes_per_function(tmp_path):
    import json
    src = """
from hotloop import hotloop

@hotloop(strict=True)
def allowlist_hits(xs: list[int], allow: list[int]) -> int:
    hits = 0
    for x in xs:
        if x in allow:
            hits += 1
    return hits

@hotloop(strict=True)
def sliding_peak(xs: list[int], w: int) -> int:
    best = 0
    n = len(xs)
    for i in range(n - w + 1):
        s = 0
        for j in range(i, i + w):
            s += xs[j]
        if s > best:
            best = s
    return best

@hotloop(strict=True)
def scan_header(text: str, reps: int) -> int:
    s = text + "!"
    acc = 0
    for i in range(reps):
        if i < len(s):
            acc += len(s)
    return acc

def levenshtein_distance(s1: str, s2: str, max_dist: int) -> int:
    m: int = len(s1)
    n: int = len(s2)
    diff: int = m - n
    if diff < 0:
        diff = -diff
    if diff > max_dist:
        return max_dist + 1
    prev: list[int] = []
    curr: list[int] = []
    for j in range(n + 1):
        prev.append(j)
        curr.append(0)
    for i in range(1, m + 1):
        curr[0] = i
        min_row: int = i
        ch1: str = s1[i - 1]
        for j in range(1, n + 1):
            cost: int = 1
            if ch1 == s2[j - 1]:
                cost = 0
            del_cost: int = prev[j] + 1
            ins_cost: int = curr[j - 1] + 1
            sub_cost: int = prev[j - 1] + cost
            val: int = del_cost
            if ins_cost < val:
                val = ins_cost
            if sub_cost < val:
                val = sub_cost
            curr[j] = val
            if val < min_row:
                min_row = val
        if min_row > max_dist:
            return max_dist + 1
        for j in range(n + 1):
            prev[j] = curr[j]
    return prev[n]

@hotloop(strict=True)
def fuzzy_match(q: str, cands: list[str], md: int) -> int:
    best = md + 1
    best_idx = -1
    for idx, c in enumerate(cands):
        d = levenshtein_distance(q, c, md)
        if d <= md and d < best:
            best = d
            best_idx = idx
    return best_idx
"""
    mod_file = tmp_path / "ux_explain_demo.py"
    mod_file.write_text(src, encoding="utf-8")
    res = run_cli("explain", "--json", str(mod_file))
    assert res.returncode == 0, res.stderr
    data = json.loads(res.stdout)
    by_name = {fn["name"]: fn for fn in data["functions"]}
    assert "loop-invariant-membership-set" in by_name["allowlist_hits"]["modes"]
    assert "myers-dp-fast-path" not in by_name["allowlist_hits"]["modes"]
    assert "sliding-window-O(N)" in by_name["sliding_peak"]["modes"]
    assert "loop-invariant-len" in by_name["scan_header"]["modes"]
    assert "myers-dp-fast-path" in by_name["fuzzy_match"]["modes"]


def test_multi_file_parallel_build_and_why(tmp_path):
    import hotloop as hl
    assert hl.why is hl.explain_fallback
    f1 = tmp_path / "m1" / "k1.py"
    f2 = tmp_path / "m2" / "k2.py"
    f1.parent.mkdir()
    f2.parent.mkdir()
    f1.write_text("from hotloop import hotloop\n@hotloop\ndef sq(n: int) -> int:\n    return n * n\n", encoding="utf-8")
    f2.write_text("from hotloop import hotloop\n@hotloop\ndef cb(n: int) -> int:\n    return n * n * n\n", encoding="utf-8")
    res = run_cli("build", str(f1), str(f2), "--jobs", "2", "--no-verify")
    assert res.returncode == 0, res.stderr
    assert (f1.parent / "fast.so").is_file()
    assert (f2.parent / "fast.so").is_file()
