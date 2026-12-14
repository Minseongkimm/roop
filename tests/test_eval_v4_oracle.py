"""Prove each v4 golden test accepts the reference and rejects the untouched fixture."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from roop.eval.runner import install_fixture, install_golden_tests
from roop.eval.suite import EvalSuite, EvalTask, load_suite

V4_ROOT: Path = Path(__file__).resolve().parents[1] / "evals" / "v4"
V4_MANIFEST: Path = V4_ROOT / "manifest.json"


def test_v4_manifest_shape() -> None:
    suite: EvalSuite = load_suite(V4_MANIFEST)
    assert suite.name == "roop-eval-v4"
    assert len(suite.tasks) == 15
    assert len({item.id for item in suite.tasks}) == 15
    assert {item.difficulty for item in suite.tasks} <= {"medium", "hard"}
    for item in suite.tasks:
        assert item.allow_paths == "src/**"
        assert item.src_files
        assert (V4_ROOT / item.golden_test).is_file()
        assert (V4_ROOT / "reference" / item.id).is_dir()
        assert len(item.src_files) <= 8


def test_each_v4_task_is_green_on_reference_and_red_on_fixture() -> None:
    suite: EvalSuite = load_suite(V4_MANIFEST)
    failures: list[str] = []
    for task in suite.tasks:
        for kind, should_pass in (("reference", True), ("fixture", False)):
            code, detail = _run(suite, task, kind)
            if (code == 0) != should_pass:
                failures.append(f"{task.id} {kind}: expected pass={should_pass} got code={code}\n{detail}")
    assert failures == []


def _run(suite: EvalSuite, task: EvalTask, kind: str) -> tuple[int, str]:
    with tempfile.TemporaryDirectory(prefix=f"roop-v4-{task.id}-{kind}-") as temporary:
        project: Path = Path(temporary)
        install_fixture(project_root=project, suite=suite)
        if kind == "reference":
            src: Path = V4_ROOT / "reference" / task.id / "src"
            for path in src.rglob("*"):
                if path.is_file():
                    target: Path = project / "src" / path.relative_to(src)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(path, target)
        install_golden_tests(project_root=project, suite=suite, task_ids=[task.id])
        completed: subprocess.CompletedProcess[str] = subprocess.run(
            task.verify_command,
            cwd=project,
            shell=True,
            check=False,
            capture_output=True,
            text=True,
        )
        return completed.returncode, (completed.stderr or completed.stdout)[-800:]
