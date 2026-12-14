"""`python -m smartgrid.dashboard`: data check, localhost binding, and the `dashboard` extra."""

import ast
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src"
sys.path.insert(0, str(SRC))

pytest.importorskip("streamlit")

from smartgrid.dashboard import __main__ as launcher  # noqa: E402
from smartgrid.dashboard import data  # noqa: E402


def _demo_files(base: Path) -> None:
    """Empty stand-ins: the launcher only checks that the files exist."""
    (base / "data" / "processed").mkdir(parents=True)
    (base / "data" / "processed" / "em_virtual.parquet").touch()
    run = base / "data" / "predictions" / "runs" / "20250101T000000Z_synthetic"
    run.mkdir(parents=True)
    (run / "GRU_val.parquet").touch()


def _record_launch(monkeypatch) -> list:
    calls = []
    monkeypatch.setattr(launcher.subprocess, "call", lambda command, env: calls.append((command, env)) or 0)
    return calls


def _option(command: list, name: str) -> str:
    return command[command.index(name) + 1]


def test_missing_data_points_to_the_readme_and_does_not_start(tmp_path, capsys, monkeypatch):
    calls = _record_launch(monkeypatch)
    assert launcher.main(["--data-dir", str(tmp_path)]) == 1
    message = capsys.readouterr().err
    assert "em_virtual.parquet" in message and "predictions/runs" in message
    assert '"Run the dashboard" in README.md' in message and len(message.splitlines()) <= 4
    assert "## Run the dashboard" in (REPO / "README.md").read_text(encoding="utf-8")
    assert not calls


def test_forecasts_alone_missing_is_reported(tmp_path, capsys, monkeypatch):
    calls = _record_launch(monkeypatch)
    (tmp_path / "data" / "processed").mkdir(parents=True)
    (tmp_path / "data" / "processed" / "em_virtual.parquet").touch()
    assert launcher.main(["--data-dir", str(tmp_path)]) == 1
    message = capsys.readouterr().err
    assert "predictions/runs" in message and "em_virtual" not in message and not calls


def test_starts_streamlit_on_localhost_with_the_data_dir(tmp_path, monkeypatch):
    calls = _record_launch(monkeypatch)
    _demo_files(tmp_path)
    assert launcher.main(["--data-dir", str(tmp_path), "--headless", "--port", "8765"]) == 0
    command, env = calls[0]
    assert command[1:4] == ["-m", "streamlit", "run"] and Path(command[4]) == launcher.APP
    assert _option(command, "--server.address") == "127.0.0.1"
    assert _option(command, "--server.port") == "8765" and _option(command, "--server.headless") == "true"
    assert env["SMARTGRID_ROOT"] == str(tmp_path.resolve())


def test_without_data_dir_the_app_data_root_is_used(tmp_path, monkeypatch):
    calls = _record_launch(monkeypatch)
    _demo_files(tmp_path)
    monkeypatch.setenv("SMARTGRID_ROOT", str(tmp_path))
    assert launcher.main([]) == 0
    command, env = calls[0]
    assert env["SMARTGRID_ROOT"] == str(tmp_path.resolve()) and "--server.port" not in command


def test_reports_are_read_from_the_repository_unless_the_data_dir_has_its_own(tmp_path):
    assert data.source_paths(tmp_path)["Benchmark"] == data.REPO_ROOT / "reports" / "benchmark.csv"
    assert data.report_text(tmp_path) == data.report_text(data.REPO_ROOT)
    (tmp_path / "reports").mkdir()
    (tmp_path / "reports" / "benchmark.csv").write_text("model\n", encoding="utf-8")
    assert data.source_paths(tmp_path)["Benchmark"] == tmp_path / "reports" / "benchmark.csv"


def _imported_names(path: Path):
    package = path.relative_to(SRC).with_suffix("").parts[:-1]
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            parent = ".".join(package[: len(package) - node.level + 1]) if node.level else ""
            module = ".".join(part for part in (parent, node.module) if part)
            yield module
            yield from (f"{module}.{alias.name}" for alias in node.names)


def _third_party_imports_of_the_dashboard() -> set:
    """Follow the dashboard's imports through the smartgrid package, function-level imports included."""
    queue, seen, third_party = list((SRC / "smartgrid" / "dashboard").glob("*.py")), set(), set()
    while queue:
        path = queue.pop()
        if path in seen:
            continue
        seen.add(path)
        for name in _imported_names(path):
            parts = name.split(".")
            if parts[0] == "smartgrid":
                for end in range(1, len(parts) + 1):  # parent packages run their __init__ too
                    target = SRC.joinpath(*parts[:end])
                    queue += [f for f in (target.with_suffix(".py"), target / "__init__.py") if f.is_file()]
            elif parts[0] not in sys.stdlib_module_names:
                third_party.add(parts[0])
    return third_party


def test_dashboard_extra_lists_every_imported_package():
    tomllib = pytest.importorskip("tomllib")  # Python 3.11+
    project = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    declared = {requirement.split(">")[0] for requirement in project["optional-dependencies"]["dashboard"]}
    assert _third_party_imports_of_the_dashboard() == declared
