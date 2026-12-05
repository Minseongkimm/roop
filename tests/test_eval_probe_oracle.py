"""Each probe task: golden tests fail on the starting tree and pass on the reference."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from roop.eval.runner import install_fixture, install_golden_tests
from roop.eval.suite import EvalSuite, EvalTask, load_suite

PROBE_ROOT: Path = Path(__file__).resolve().parents[1] / "evals" / "probe"
PROBE_MANIFEST: Path = PROBE_ROOT / "manifest.json"


def test_probe_manifest_shape() -> None:
    suite: EvalSuite = load_suite(PROBE_MANIFEST)
    assert suite.name == "roop-eval-probe"
    assert len(suite.tasks) == 8
    assert {item.difficulty for item in suite.tasks} == {"easy", "medium", "hard"}
    for item in suite.tasks:
        assert item.fixture and (PROBE_ROOT / item.fixture).is_dir()
        assert item.src_files and item.golden_test
        assert (PROBE_ROOT / item.golden_test).is_file()
        assert (PROBE_ROOT / "reference" / item.id).is_dir()
        # the starting tree never contains the golden tests or the reference answer
        assert not (PROBE_ROOT / item.fixture / "tests").exists()


def test_task_fixture_is_installed_per_task(tmp_path: Path) -> None:
    suite: EvalSuite = load_suite(PROBE_MANIFEST)
    task: EvalTask = next(item for item in suite.tasks if item.id == "bug-window-avg")
    install_fixture(project_root=tmp_path, suite=suite, task=task)
    assert (tmp_path / "src" / "stats.py").is_file()
    assert not (tmp_path / "src" / "limiter.py").exists()  # other tasks' files do not leak in


def test_each_probe_task_is_red_on_the_start_and_green_on_the_reference() -> None:
    suite: EvalSuite = load_suite(PROBE_MANIFEST)
    failures: list[str] = []
    for task in suite.tasks:
        for kind, should_pass in (("reference", True), ("start", False)):
            code, detail = _run(suite, task, kind)
            if (code == 0) != should_pass:
                failures.append(f"{task.id} {kind}: expected pass={should_pass} got code={code}\n{detail}")
    assert failures == []


def _run(suite: EvalSuite, task: EvalTask, kind: str) -> tuple[int, str]:
    with tempfile.TemporaryDirectory(prefix=f"roop-probe-{task.id}-{kind}-") as temporary:
        project: Path = Path(temporary)
        install_fixture(project_root=project, suite=suite, task=task)
        if kind == "reference":
            overlay: Path = PROBE_ROOT / "reference" / task.id / "src"
            for path in overlay.rglob("*"):
                if path.is_file():
                    target: Path = project / "src" / path.relative_to(overlay)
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
            timeout=60,
        )
        return completed.returncode, (completed.stderr or completed.stdout)[-800:]
