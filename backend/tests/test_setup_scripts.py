"""start.py, the one command: spotting unusable packages, packing for another Mac, keeping the app running."""
import json
import os
import platform
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _project(tmp_path):
    project = tmp_path / "Project"
    (project / "backend").mkdir(parents=True)
    (project / "frontend").mkdir()
    shutil.copy(ROOT / "start.py", project / "start.py")
    return project


def _run(project, *args):
    return subprocess.run([sys.executable, str(project / "start.py"), *args], capture_output=True, text=True)


def test_check_reports_missing_packages(tmp_path):
    res = _run(_project(tmp_path), "check")
    assert res.returncode == 1
    assert "Backend packages: not installed" in res.stdout and "Frontend packages: not installed" in res.stdout


def test_check_spots_a_venv_made_somewhere_else(tmp_path):
    project = _project(tmp_path)
    venv = project / "backend" / ".venv"
    (venv / "bin").mkdir(parents=True)
    (venv / "bin" / "python").symlink_to(sys.executable)
    (venv / "pyvenv.cfg").write_text("command = /usr/bin/python3 -m venv /Users/someone/Project/backend/.venv\n")
    assert "made in another folder or on another Mac" in _run(project, "check").stdout


@pytest.mark.skipif(platform.system() != "Darwin", reason="quarantine marks are macOS only")
def test_check_spots_files_macos_would_block(tmp_path):
    project = _project(tmp_path)
    native = project / "frontend" / "node_modules" / "x.node"
    native.parent.mkdir(parents=True)
    native.write_text("x")
    subprocess.run(["xattr", "-w", "com.apple.quarantine", "0081;00000000;test;", str(native)], check=True)
    assert "Frontend packages: copied from another machine" in _run(project, "check").stdout


def test_check_notices_a_changed_package_list(tmp_path):
    project = _project(tmp_path)
    venv = project / "backend" / ".venv"
    (venv / "bin").mkdir(parents=True)
    # stands in for a healthy venv: runs the real interpreter, which has the real packages
    wrapper = venv / "bin" / "python"
    wrapper.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    wrapper.chmod(0o755)
    (project / "backend" / ".env").write_text("")
    modules = project / "frontend" / "node_modules"
    for name, code in (("rollup", ""), ("esbuild", "exports.transformSync = () => {};"), ("thing", "")):
        (modules / name).mkdir(parents=True)
        (modules / name / "index.js").write_text(code)
        (modules / name / "package.json").write_text('{"version": "1.0.0"}')
    (modules / ".bin").mkdir()
    (modules / ".bin" / "vite").write_text("")
    (project / "frontend" / "package.json").write_text('{"dependencies": {"thing": "^1.0.0"}}')
    lock = project / "frontend" / "package-lock.json"
    lock.write_text('{"packages": {"node_modules/thing": {"version": "1.0.0"}}}')
    requirements = project / "backend" / "requirements.txt"
    requirements.write_text(f"pytest=={pytest.__version__}\n")

    ready = _run(project, "check")
    assert ready.returncode == 0, ready.stdout

    versions = project / "requirements.txt"
    versions.write_text("# needs-python: 2.0\n# needs-node: 999\n-r backend/requirements.txt\n")
    other = _run(project, "check")
    assert other.returncode == 2
    assert "requirements.txt says 2.0" in other.stdout and "older than the 999" in other.stdout
    versions.unlink()

    requirements.write_text("pytest==0.0.1\n")
    lock.write_text('{"packages": {"node_modules/thing": {"version": "2.0.0"}}}')
    changed = _run(project, "check")
    assert changed.returncode == 2
    assert "do not match requirements.txt" in changed.stdout and "do not match package-lock.json" in changed.stdout


def test_missing_programs_are_named(tmp_path, monkeypatch):
    sys.path.insert(0, str(ROOT))
    import start

    (tmp_path / "requirements.txt").write_text("# needs-tools: ls no-such-program-xyz\n")
    monkeypatch.setattr(start, "ROOT", tmp_path)
    assert start.missing_tools() == ["no-such-program-xyz"]


def _start_module(monkeypatch, project):
    sys.path.insert(0, str(ROOT))
    import start

    for name, path in (("ROOT", project), ("BACKEND", project / "backend"), ("FRONTEND", project / "frontend"),
                       ("VENV", project / "backend" / ".venv"),
                       ("NODE_MODULES", project / "frontend" / "node_modules")):
        monkeypatch.setattr(start, name, path)
    for name in ("choose_python", "ready_node", "stop"):
        monkeypatch.setattr(start, name, lambda *a, **k: None)
    return start


@pytest.mark.parametrize("download_works", [True, False])
def test_fresh_setup_touches_only_packages_and_restores_them_on_failure(tmp_path, monkeypatch, download_works):
    start = _start_module(monkeypatch, tmp_path)
    keep = ["backend/app/logic.py", "backend/data/portfolio.db", "backend/.env", "frontend/src/App.tsx"]
    for rel in keep + ["backend/.venv/old.txt", "frontend/node_modules/old.txt"]:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(rel)

    def install():
        for folder in (start.VENV, start.NODE_MODULES):
            folder.mkdir()
            (folder / "new.txt").write_text("new")
        if not download_works:
            raise start.Stop("download failed")

    monkeypatch.setattr(start, "setup", install)
    if download_works:
        start.fresh_setup()
    else:
        with pytest.raises(start.Stop):
            start.fresh_setup()

    for folder in (start.VENV, start.NODE_MODULES):
        assert [p.name for p in folder.iterdir()] == ["new.txt" if download_works else "old.txt"]
        assert not folder.with_name(folder.name + ".old").exists()
    assert all((tmp_path / rel).read_text() == rel for rel in keep)


def test_fresh_setup_after_a_cut_off_run_keeps_the_copy_that_works(tmp_path, monkeypatch):
    start = _start_module(monkeypatch, tmp_path)
    for rel in ("backend/.venv/half.txt", "backend/.venv.old/good.txt"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(rel)
    monkeypatch.setattr(start, "venv_problem", lambda: "packages are missing")

    def install():
        raise start.Stop("download failed")

    monkeypatch.setattr(start, "setup", install)
    with pytest.raises(start.Stop):
        start.fresh_setup()

    assert [p.name for p in start.VENV.iterdir()] == ["good.txt"]


def test_screen_packages_folder_is_removed_not_just_emptied(tmp_path, monkeypatch):
    start = _start_module(monkeypatch, tmp_path)
    (tmp_path / "frontend" / "node_modules" / "vite").mkdir(parents=True)
    seen = []
    monkeypatch.setattr(start, "download", lambda cmd, cwd=None: seen.append(start.NODE_MODULES.exists()))

    start.install_screen_packages()

    assert seen == [False]  # a kept folder would keep the macOS mark


@pytest.mark.parametrize("typed,expected", [(["source /x/.venv/bin/activate", "y"], True),
                                            (["source /x/.venv/bin/activate", ""], False), (["yes"], True)])
def test_a_line_typed_by_the_editor_is_not_an_answer(tmp_path, monkeypatch, typed, expected):
    start = _start_module(monkeypatch, tmp_path)
    lines = iter(typed)
    monkeypatch.setattr("builtins.input", lambda prompt="": next(lines))

    assert start.ask("Install?") is expected


def test_report_text_carries_nothing_private(tmp_path, monkeypatch):
    start = _start_module(monkeypatch, tmp_path)
    (tmp_path / "backend").mkdir()
    (tmp_path / "backend" / ".env").write_text("APP_AUTH_PASSWORD=hunter22\nKITE_API_KEY=abcd1234efgh\n")
    text = start.redact(f"login hunter22 key abcd1234efgh bot123456:AAH-secretpart mail a.b@example.com "
                        f"https://user:pw@host.test token=zzzzzzzzzz {Path.home()}/x")
    for private in ("hunter22", "abcd1234efgh", "AAH-secretpart", "a.b@example.com", "user:pw", "zzzzzzzzzz",
                    str(Path.home())):
        assert private not in text


@pytest.mark.parametrize("flags,with_secrets", [(["--no-secrets"], False), ([], True)])
def test_pack_leaves_out_packages_and_keeps_keys_by_default(tmp_path, flags, with_secrets):
    project = _project(tmp_path)
    for rel in ("backend/app/main.py", "backend/.env", "backend/.env.example", "backend/data/tradebooks/t.csv",
                "backend/data/backups/old.db", "backend/.venv/lib.so", "frontend/node_modules/x.node", ".app.pid"):
        path = project / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x")
    with sqlite3.connect(project / "backend" / "data" / "portfolio.db") as con:
        con.execute("pragma journal_mode=wal")
        con.execute("create table t(x)")
        con.execute("insert into t values (7)")

    res = _run(project, "pack", *flags)

    assert res.returncode == 0, res.stdout + res.stderr
    (archive,) = tmp_path.glob("AlphaNeuron_transfer_*.zip")
    names = {n for n in zipfile.ZipFile(archive).namelist() if not n.endswith("/")}
    expected = {"start.py", "backend/app/main.py", "backend/.env.example", "backend/data/portfolio.db"}
    if with_secrets:
        expected |= {"backend/.env", "backend/data/tradebooks/t.csv"}
    assert names == {f"Project/{n}" for n in expected}


def _wait(condition, seconds=15.0):
    end = time.time() + seconds
    while time.time() < end:
        if condition():
            return True
        time.sleep(0.1)
    return False


def test_supervisor_restarts_a_crash_and_stops_everything(tmp_path):
    """backend exits once by itself (a crash), is restarted on SIGUSR1, and nothing survives a stop."""
    child = tmp_path / "child.py"
    child.write_text("import os, sys, time\n"
                     "open(sys.argv[1], 'a').write(f'{os.getpid()}\\n')\n"
                     "if len(open(sys.argv[1]).readlines()) == 1: sys.exit(1)\n"
                     "time.sleep(60)\n")
    starts = tmp_path / "starts.txt"
    commands = {"backend": ([sys.executable, str(child), str(starts)], str(tmp_path))}
    code = (f"import json, sys; sys.path.insert(0, {str(ROOT)!r}); import start; "
            f"start.supervise(json.loads({json.dumps(commands)!r}), delay=0.2)")
    supervisor = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.DEVNULL)
    pids = lambda: [int(x) for x in starts.read_text().split()] if starts.exists() else []
    try:
        assert _wait(lambda: len(pids()) == 2), "not restarted after a crash"
        supervisor.send_signal(signal.SIGUSR1)
        assert _wait(lambda: len(pids()) == 3), "not restarted on request"
        supervisor.terminate()
        supervisor.wait(timeout=15)
    finally:
        if supervisor.poll() is None:
            supervisor.kill()
    for pid in pids():
        with pytest.raises(OSError):
            os.kill(pid, 0)
