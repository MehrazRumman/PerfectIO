"""Keep the profiling entry point runnable in ordinary CI (see #42)."""

import subprocess
import sys
from pathlib import Path

import pytest

BENCHMARK = Path(__file__).resolve().parent.parent / "benchmarks" / "run.py"


@pytest.mark.benchmark
def test_benchmark_script_runs_with_a_tiny_workload():
    assert BENCHMARK.is_file(), f"profiling target is missing: {BENCHMARK}"
    result = subprocess.run(
        [
            sys.executable,
            str(BENCHMARK),
            "--tasks",
            "2",
            "--checkpoints",
            "2",
            "--repeats",
            "1",
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "PerfectIO native kernel median" in result.stdout
