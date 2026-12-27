#!/usr/bin/env python3
"""AlphaNeuron - the one file you run.

    python3 start.py                  check this Mac, install what is missing or changed, start the app
    python3 start.py stop             stop the app
    python3 start.py restart          restart the backend only (add --backup for a database copy first)
    python3 start.py setup            check and install, without starting
    python3 start.py setup --fresh    download all packages again (your code and data are not touched)
    python3 start.py report           what is wrong on this Mac, without keys, to send for help
    python3 start.py check            only check: exit 0 = ready, 1 = cannot run, 2 = versions differ
    python3 start.py pack             zip for moving to another Mac (--no-secrets: without keys/tradebooks)
    python3 start.py logs [hours]     plain summary of recent problems (add --ai or --json)

Helpers in tools/ are run from here (or by the app and git); you do not need to run them.
Keep this file runnable by Python 3.9 (the macOS one), standard library only: it runs before anything
is installed.
"""
from __future__ import annotations

import json
import os
import platform
import re
import secrets
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"
VENV = BACKEND / ".venv"
VENV_PY = VENV / "bin" / "python"
NODE_MODULES = FRONTEND / "node_modules"
DB = BACKEND / "data" / "portfolio.db"
PID_FILE = ROOT / ".app.pid"
PORTS = {"backend": 8000, "frontend": 5173}
MAC = platform.system() == "Darwin"


class Stop(Exception):
    """A problem the user has to fix; the message says how."""


def ok(text):
    print(f"  \033[32m✓\033[0m {text}", flush=True)


def warn(text):
    print(f"  \033[33m!\033[0m {text}", flush=True)


def step(text):
    print(f"\n\033[1m{text}\033[0m", flush=True)


def run(cmd, cwd=None, env=None):
    """Run a command, showing its output; stop with a clear message if it fails."""
    res = subprocess.run([str(c) for c in cmd], cwd=cwd, env=env)
    if res.returncode:
        raise Stop(f"'{' '.join(str(c) for c in cmd)}' failed (see the messages above)")


def download(cmd, cwd=None):
    """An install that needs the internet: a brief network problem gets one more try."""
    try:
        run(cmd, cwd=cwd)
    except Stop:
        warn("Download failed - trying once more in 10 seconds")
        time.sleep(10)
        run(cmd, cwd=cwd)


def output(cmd, cwd=None):
    """Output of a command, or None if it is missing or fails."""
    try:
        res = subprocess.run([str(c) for c in cmd], cwd=cwd, capture_output=True, text=True, timeout=180)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return res.stdout.strip() if res.returncode == 0 else None


# ── versions ─────────────────────────────────────────────────────────────────
def wanted(tool):
    """"3.14" from the line "# needs-python: 3.14" in requirements.txt (None if there is no such line)."""
    try:
        text = (ROOT / "requirements.txt").read_text()
    except OSError:
        return None
    found = re.search(rf"^#\s*needs-{tool}:\s*([0-9]+(?:\.[0-9]+)?)\s*$", text, re.M)
    return found.group(1) if found else None


def python_version(python):
    return output([python, "-c", "import sys; print('%d.%d' % sys.version_info[:2])"])


def node_version():
    found = output(["node", "-p", "process.versions.node"])
    return tuple(int(x) for x in found.split(".")[:2]) if found else None


def missing_tools():
    """Programs on the "# needs-tools:" line of requirements.txt that are not on this Mac."""
    try:
        text = (ROOT / "requirements.txt").read_text()
    except OSError:
        return []
    line = re.search(r"^#\s*needs-tools:(.*)$", text, re.M)
    return [tool for tool in (line.group(1).split() if line else []) if not shutil.which(tool)]


def warn_missing_tools():
    missing = missing_tools()
    if missing:
        warn(f"Not found on this Mac: {', '.join(missing)} (see requirements.txt). Database copies or "
             "packing may fail; macOS: xcode-select --install")


def python_off():
    """The app's packages run on another Python than requirements.txt names, or None."""
    want, have = wanted("python"), python_version(VENV_PY)
    return f"the app's packages use Python {have}, requirements.txt says {want}" if want and have != want else None


def node_off():
    want, have = wanted("node"), node_version()
    if want and have and have[0] < int(want.split(".")[0]):
        return f"Node {have[0]}.{have[1]} is older than the {want} in requirements.txt"
    return None


# ── checks ───────────────────────────────────────────────────────────────────
def quarantined(folder):
    """macOS marks files copied or unzipped from elsewhere and blocks them when loaded (with an offer to
    delete them). Look for the mark before loading anything."""
    return MAC and folder.is_dir() and bool(output(["find", folder, "-xattrname", "com.apple.quarantine", "-print"]))


def venv_problem():
    """Why backend/.venv cannot be used here, or None."""
    if not VENV.is_dir():
        return "not installed"
    if quarantined(VENV):
        return "copied from another machine (macOS would block it)"
    if output([VENV_PY, "-c", "import sys; sys.exit(sys.version_info < (3, 11))"]) is None:
        return "its Python is missing or too old"
    cfg = VENV / "pyvenv.cfg"
    made = re.search(r"^command = .* -m venv (?:--\S+ )*(.+)$", cfg.read_text(), re.M) if cfg.is_file() else None
    if made and not (os.path.exists(made.group(1)) and os.path.samefile(made.group(1), VENV)):
        return "made in another folder or on another Mac"
    if output([VENV_PY, "-c", "import fastapi, uvicorn, sqlalchemy, numpy, pandas"]) is None:
        return "packages are missing or do not load"
    return None


def node_problem():
    """Why frontend/node_modules cannot be used here, or None."""
    if not NODE_MODULES.is_dir():
        return "not installed"
    if quarantined(NODE_MODULES):
        return "copied from another machine (macOS would block it)"
    if not (NODE_MODULES / ".bin" / "vite").exists():
        return "incomplete"
    probe = "require('rollup'); require('esbuild').transformSync('1')"
    if output(["node", "-e", probe], cwd=FRONTEND) is None:
        return "a part made for this kind of Mac is missing or does not load"
    return None


_PIN_CHECK = r"""
import re, sys
from importlib.metadata import version
for line in open(sys.argv[1]):
    pin = re.match(r"\s*([A-Za-z0-9_.-]+)(?:\[[^\]]*\])?==([^\s;#]+)\s*(?:#.*)?$", line)
    if pin and version(pin[1]) != pin[2]:
        sys.exit(1)
"""


def venv_outdated():
    """The app was updated and its Python package list no longer matches what is installed."""
    if output([VENV_PY, "-c", _PIN_CHECK, BACKEND / "requirements.txt"]) is None:
        return "do not match requirements.txt"
    return None


def node_outdated():
    try:
        app = json.loads((FRONTEND / "package.json").read_text())
        lock = json.loads((FRONTEND / "package-lock.json").read_text())["packages"]
        for name in {**app.get("dependencies", {}), **app.get("devDependencies", {})}:
            have = json.loads((NODE_MODULES / name / "package.json").read_text())["version"]
            if have != lock[f"node_modules/{name}"]["version"]:
                return "do not match package-lock.json"
    except (OSError, KeyError, ValueError):
        return "do not match package-lock.json"
    return None


def check(quiet=False):
    """0 = ready, 1 = cannot run as it is, 2 = would run, but versions or package lists differ."""
    say = (lambda _: None) if quiet else print
    broken = [("Backend packages", venv_problem()), ("Frontend packages", node_problem()),
              ("Settings", None if (BACKEND / ".env").is_file() else "backend/.env is not there yet")]
    for what, why in broken:
        if why:
            say(f"{what}: {why}")
    if any(why for _, why in broken):
        return 1
    old = [("Backend packages", venv_outdated()), ("Frontend packages", node_outdated()),
           ("Python", python_off()), ("Node", node_off())]
    for what, why in old:
        if why:
            say(f"{what}: {why}")
    return 2 if any(why for _, why in old) else 0


# ── setup ────────────────────────────────────────────────────────────────────
def ask(question):
    """Yes/no from the keyboard. VS Code types its "source .../activate" line into the task terminal; that
    must not be taken as the answer."""
    try:
        import termios
        termios.tcflush(sys.stdin, termios.TCIFLUSH)  # drop anything typed before the question
    except Exception:  # no termios, or no real terminal
        pass
    while True:
        try:
            answer = input(f"  {question} [y/N] ").strip().lower()
        except EOFError:
            return False
        if answer in ("", "n", "no", "y", "yes"):
            return answer.startswith("y")
        warn("Please type y or n, then Enter")


def offer_brew(action, formula, what):
    command = f"brew {action} {formula}"
    if not shutil.which("brew"):
        raise Stop(f"{what}. Install Homebrew first (https://brew.sh), then run this again.")
    if not sys.stdin.isatty() or not ask(f"{what}. Run '{command}' now?"):
        raise Stop(f"{what}. Run: {command}")
    run(["brew", action, formula])


def find_python(want=None):
    """A Python of exactly version `want`; without it, any 3.11 or newer."""
    names = [f"python{want}"] if want else ["python3.14", "python3.13", "python3.12", "python3.11"]
    for name in names + ["python3"]:
        path = shutil.which(name)
        have = python_version(path) if path else None
        if have and (have == want if want else tuple(map(int, have.split("."))) >= (3, 11)):
            return path
    return None


def choose_python():
    """The Python from requirements.txt, offering to install it. Saying no keeps any 3.11+ that is there."""
    want = wanted("python")
    python = find_python(want)
    if python:
        return python
    try:
        offer_brew("install", f"python@{want or '3.14'}", f"Python {want or '3.11 or newer'} not found")
    except Stop as declined:
        python = find_python()
        if not python:
            raise
        warn(f"{declined} - carrying on with {python}")
        return python
    python = find_python(want)
    if not python:
        raise Stop("Python still not found - open a new terminal and run this again")
    return python


def node_new_enough():
    """Can the app run on it at all."""
    have = node_version()
    return bool(have) and have >= (20, 19)


def ready_node():
    if not shutil.which("node"):
        offer_brew("install", "node", "Node.js not found")
    problem = node_off() or (None if node_new_enough() else "Node.js is older than 20.19")
    if problem:
        try:
            offer_brew("upgrade", "node", problem)
        except Stop as declined:
            if not node_new_enough():
                raise
            warn(f"{declined} - carrying on with the installed Node")
        if not node_new_enough():
            raise Stop("The old Node.js is still the one in use - check 'which node'")
    if not shutil.which("npm"):
        raise Stop("npm not found (comes with Node.js)")


def create_settings():
    env = BACKEND / ".env"
    if env.is_file():
        ok("backend/.env already exists - left unchanged")
        return
    text = (BACKEND / ".env.example").read_text()
    env.write_text(text.replace("AUTH_JWT_SECRET=dev-only-change-in-production",
                                f"AUTH_JWT_SECRET={secrets.token_urlsafe(48)}"))
    ok("Created backend/.env from .env.example (with a fresh AUTH_JWT_SECRET)")
    warn("Optional: edit backend/.env for Kite API keys, Telegram bot, AI provider")


def install_screen_packages():
    how = "ci" if (FRONTEND / "package-lock.json").is_file() else "install"
    if NODE_MODULES.is_dir():
        # npm ci empties this folder but keeps the folder, and with it the macOS "came from elsewhere" mark
        shutil.rmtree(NODE_MODULES)  # installed packages only; downloaded again just below
    download(["npm", how, "--no-audit", "--no-fund", "--loglevel=error"], cwd=FRONTEND)
    ok(f"Installed with npm {how}")


def setup():
    step("1/4  Checking this machine")
    ok(f"macOS {platform.mac_ver()[0]}, {platform.machine()}" if MAC else f"{platform.system()}, {platform.machine()}")
    python = choose_python()
    ok(f"{output([python, '--version'])} ({python})")
    ready_node()
    ok(f"Node {output(['node', '--version'])}")
    warn_missing_tools()

    step("2/4  Backend (Python packages)")
    problem = venv_problem()
    if not problem and python_off() and python_version(python) == wanted("python"):
        problem = python_off()
    if problem:
        if VENV.is_dir():
            warn(f"backend/.venv: {problem} - building it again")
            shutil.rmtree(VENV)  # installed packages only; downloaded again just below
        run([python, "-m", "venv", VENV])
        download([VENV_PY, "-m", "pip", "install", "--quiet", "--upgrade", "pip"])
    download([VENV_PY, "-m", "pip", "install", "--quiet", "-r", "requirements.txt"], cwd=BACKEND)
    ok("Installed backend/requirements.txt")
    (BACKEND / "data").mkdir(exist_ok=True)
    create_settings()
    if DB.is_file():
        ok("Database found: backend/data/portfolio.db")
    else:
        warn("No database yet - an empty one is created on first start (import your tradebook in the app)")

    step("3/4  Frontend (Node packages)")
    if not node_problem() and not node_outdated():
        ok("Already match - left as they are")
    else:
        install_screen_packages()

    step("4/4  Verifying")
    left = venv_problem() or node_problem()
    if left:
        raise Stop(f"Packages still not usable: {left}")
    ok("Installed packages load on this machine")
    if output([VENV_PY, "-c", "import app.main"], cwd=BACKEND) is None:
        raise Stop("Backend import failed - run: cd backend && .venv/bin/python -c 'import app.main'")
    ok("Backend imports cleanly")


def ensure_ready():
    """What a start needs: sort out anything missing, copied or out of date."""
    state = check()
    if state == 0:
        return
    print("Running setup first (downloading packages needs internet)...")
    try:
        setup()
    except Stop as problem:
        if state != 2:
            raise
        warn(f"Could not update the packages, starting with the installed ones: {problem}")


def fresh_setup():
    """Download every package again. Only backend/.venv and frontend/node_modules are involved: they are
    moved aside first and put back if the new install fails, so a failure never leaves you with less."""
    choose_python()  # make sure the tools are there before touching anything
    ready_node()
    stop(quiet=True)
    moved = []
    for folder in (VENV, NODE_MODULES):
        aside = folder.with_name(folder.name + ".old")
        if aside.is_dir():  # an earlier run was cut off (terminal closed): keep whichever copy works
            if folder.is_dir() and not (venv_problem if folder == VENV else node_problem)():
                shutil.rmtree(aside)
            else:
                shutil.rmtree(folder, ignore_errors=True)
                aside.rename(folder)
        if folder.is_dir():
            folder.rename(aside)
            moved.append((folder, aside))
    try:
        setup()
    except BaseException:  # also Ctrl+C
        for folder, aside in moved:
            shutil.rmtree(folder, ignore_errors=True)
            aside.rename(folder)
        if moved:
            warn("The new install did not finish - your previous packages are back")
        raise
    for _, aside in moved:
        shutil.rmtree(aside, ignore_errors=True)


# ── help when it does not work ───────────────────────────────────────────────
def redact(text):
    """Nothing private leaves in the report: values from backend/.env, tokens, e-mails, the user name."""
    env = BACKEND / ".env"
    if env.is_file():
        for line in env.read_text(errors="replace").splitlines():
            name, _, value = line.partition("=")
            value = value.strip().strip("\"'")
            private = re.search(r"KEY|SECRET|TOKEN|PASSWORD|USERNAME|CHAT_ID", name)
            if not name.startswith("#") and len(value) >= (4 if private else 24):
                text = text.replace(value, "***")
    for pattern, put in ((r"bot\d+:[\w-]+", "bot***"), (r"eyJ[\w.-]{16,}", "***"),
                         (r"(?i)((?:token|api[_-]?key|secret|password|authorization)[\"'=: ]+)[^\s\"'&]{6,}", r"\1***"),
                         (r"://[^/@\s]+@", "://***@"), (r"[\w.+-]+@[\w-]+\.[\w.]+", "***@***")):
        text = re.sub(pattern, put, text)
    return text.replace(str(Path.home()), "~")


def why_it_fails(cmd, cwd):
    """The last lines a command prints when it fails; "ok" when it works."""
    try:
        res = subprocess.run([str(c) for c in cmd], cwd=cwd, capture_output=True, text=True, timeout=180)
    except (OSError, subprocess.TimeoutExpired) as problem:
        return str(problem)
    if res.returncode == 0:
        return "ok"
    return "\n    " + "\n    ".join((res.stderr or res.stdout).strip().splitlines()[-6:])


def report():
    """Collect what is needed to see why the app will not run here, and save it to a file."""
    marked = (output(["find", ROOT, "-xattrname", "com.apple.quarantine", "-print"]) or "").splitlines() if MAC else []
    native = [p for p in marked if p.endswith((".node", ".so", ".dylib", "esbuild"))]
    lines = [f"AlphaNeuron report, {datetime.now():%Y-%m-%d %H:%M}",
             f"Mac: {platform.mac_ver()[0] or platform.system()}, {platform.machine()}",
             f"Wanted: Python {wanted('python')}, Node {wanted('node')}",
             f"This python3: {platform.python_version()}; packages' Python: {python_version(VENV_PY) or 'none'}",
             f"Node: {'.'.join(map(str, node_version() or ())) or 'not found'}",
             f"Missing programs: {', '.join(missing_tools()) or 'none'}",
             f"Backend packages: {venv_problem() or venv_outdated() or 'ok'}",
             f"Screen packages: {node_problem() or node_outdated() or 'ok'}",
             f"Files marked as 'came from elsewhere': {len(marked)} (programs among them: {len(native)})",
             *[f"    {Path(p).relative_to(ROOT)}" for p in native[:5]],
             "Loading screen packages: " + why_it_fails(
                 ["node", "-e", "require('rollup'); require('esbuild').transformSync('1')"], FRONTEND),
             "Loading the backend: " + why_it_fails([VENV_PY, "-c", "import app.main"], BACKEND)]
    log = BACKEND / "logs" / "alphaneuron.log"
    errors = []
    if log.is_file():
        errors = [line[:200] for line in log.read_text(errors="replace").splitlines() if " ERROR " in line][-10:]
    lines += ["Last errors in the log:", *([f"    {line}" for line in errors] or ["    none"])]
    text = redact("\n".join(lines))
    target = ROOT / "alphaneuron_report.txt"
    target.write_text(text + "\n")
    print(text)
    print(f"\nSaved to {target.name}. Read it before sending; it may name stocks from your log.")


# ── running ──────────────────────────────────────────────────────────────────
def command_of(pid):
    return output(["ps", "-o", "command=", "-p", str(pid)]) or ""


def alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def listeners(port):
    found = output(["lsof", "-ti", f"tcp:{port}", "-sTCP:LISTEN"])
    return [int(p) for p in found.split()] if found else []


def supervisor_pid():
    """Process id of a running python3 start.py, or None."""
    try:
        pid = int(PID_FILE.read_text())
    except (OSError, ValueError):
        return None
    return pid if "start.py" in command_of(pid) else None


def end(pid, seconds=15):
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.kill(pid, sig)
        except OSError:
            return
        for _ in range(seconds * 10):
            if not alive(pid):
                return
            time.sleep(0.1)


def stop(quiet=False):
    """Stop the running app. Only touches this app's own processes."""
    stopped = False
    pid = supervisor_pid()
    if pid and pid != os.getpid():
        end(pid, 30)
        stopped = True
    for name, port in PORTS.items():
        for pid in listeners(port):
            command = command_of(pid)
            ours = "app.main:app" in command if name == "backend" else str(FRONTEND) in command
            if not ours:
                raise Stop(f"Port {port} is used by another program (pid {pid}: {command[:80]}). Close it first.")
            end(pid)
            stopped = True
    if PID_FILE.is_file() and not supervisor_pid():
        PID_FILE.unlink()
    if not quiet:
        print("Stopped." if stopped else "The app was not running.")


def app_commands():
    return {
        "backend": ([str(VENV_PY), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000"], BACKEND),
        # Vite directly ("npm run dev"): nothing is downloaded, and a company npm wrapper could stop to
        # ask for a login, which a background process cannot show.
        "frontend": ([str(NODE_MODULES / ".bin" / "vite")], FRONTEND),
    }


def signal_group(proc, sig):
    try:
        os.killpg(proc.pid, sig)
    except OSError:
        pass


def supervise(commands, delay=3.0):
    """Keep every command running until this process is told to stop. SIGUSR1 restarts the backend."""
    wanted = {"stop": False, "restart": False}

    def on_stop(*_):
        wanted["stop"] = True

    def on_restart(*_):
        wanted["restart"] = True

    for name in ("SIGINT", "SIGTERM", "SIGHUP"):
        signal.signal(getattr(signal, name), on_stop)
    signal.signal(signal.SIGUSR1, on_restart)
    running, again_at = {}, {name: 0.0 for name in commands}
    started_at, quick = {}, {name: 0 for name in commands}
    try:
        while not wanted["stop"]:
            if wanted["restart"] and "backend" in running:
                wanted["restart"] = False
                signal_group(running["backend"], signal.SIGTERM)
                try:
                    running["backend"].wait(timeout=30)
                except subprocess.TimeoutExpired:
                    signal_group(running["backend"], signal.SIGKILL)
                    running["backend"].wait()
                del running["backend"]
                again_at["backend"] = 0.0
            for name, (cmd, cwd) in commands.items():
                proc = running.get(name)
                if proc and proc.poll() is not None:
                    quick[name] = quick[name] + 1 if time.time() - started_at[name] < 60 else 1
                    wait = delay * min(quick[name], 10)
                    print(f"[{name}] stopped unexpectedly - starting again in {wait:g}s", flush=True)
                    if quick[name] == 3:
                        warn(f"The {name} keeps stopping. Read the error above, or run python3 start.py logs in another "
                             "terminal. If a package is the cause: Ctrl+C, then python3 start.py setup --fresh")
                    signal_group(proc, signal.SIGKILL)  # whatever it left behind
                    del running[name]
                    again_at[name] = time.time() + wait
                elif not proc and time.time() >= again_at[name]:
                    print(f"[{name}] starting...", flush=True)
                    # its own process group: stopping takes its helper processes with it
                    running[name] = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.DEVNULL, start_new_session=True)
                    started_at[name] = time.time()
            time.sleep(0.2)
    finally:
        for proc in running.values():
            signal_group(proc, signal.SIGTERM)
        for proc in running.values():
            try:
                proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                signal_group(proc, signal.SIGKILL)


def housekeeping():
    """Database copy if older than a day, and old pre-change copies removed. Runs in the background."""
    script = ROOT / "tools/backup_and_cleanup.sh"
    if script.is_file():
        with open(Path(tempfile.gettempdir()) / "alpha_prune.log", "w") as log:
            subprocess.Popen(["bash", str(script), "--no-git"], stdout=log, stderr=log, start_new_session=True)


def show_summary():
    """Once the backend answers, print the top of the log summary (problems of the last 24 hours)."""
    for _ in range(120):
        if listeners(PORTS["backend"]):
            break
        time.sleep(1)
    else:
        warn("The backend is not up after 2 minutes - see the messages above")
        return
    time.sleep(3)
    res = subprocess.run([str(VENV_PY), "-m", "app.services.log_summary", "--hours", "24"], cwd=BACKEND,
                         capture_output=True, text=True, env={**os.environ, "PYTHONPATH": "."})
    lines = [line[:150] for line in res.stdout.splitlines() if line.strip() and "meaning:" not in line]
    if lines:
        print("\n" + "\n".join(lines[:10]) + "\n  ... full summary: python3 start.py logs\n", flush=True)


def start():
    print("Starting AlphaNeuron...")
    stop(quiet=True)
    ensure_ready()
    warn_missing_tools()
    if (ROOT / "tools/protect_files.sh").is_file() and subprocess.run(["bash", str(ROOT / "tools/protect_files.sh"), "verify"]).returncode:
        warn("Protected files are missing - see above")
    housekeeping()
    PID_FILE.write_text(str(os.getpid()))
    print("App: http://127.0.0.1:5173   Backend: http://127.0.0.1:8000   (Ctrl+C stops both)", flush=True)
    threading.Thread(target=show_summary, daemon=True).start()
    try:
        supervise(app_commands())
    finally:
        PID_FILE.unlink(missing_ok=True)
        print("Stopped.")


def copy_database(target):
    """Consistent copy of the live database (safe while the app is running), checked before use."""
    source, copy = sqlite3.connect(str(DB), timeout=30), sqlite3.connect(str(target))
    try:
        source.backup(copy)
        if copy.execute("pragma integrity_check").fetchone()[0] != "ok":
            raise Stop("database copy failed its check")
    finally:
        copy.close()
        source.close()
    for side in ("-wal", "-shm"):
        Path(str(target) + side).unlink(missing_ok=True)


def restart(backup=False):
    pid = supervisor_pid()
    if not pid:
        raise Stop("The app is not running. Start it with python3 start.py")
    if backup:
        target = BACKEND / "data" / "backups" / f"portfolio_manual_{datetime.now():%Y%m%d_%H%M%S}.db"
        target.parent.mkdir(parents=True, exist_ok=True)
        copy_database(target)
        ok(f"Database copied to {target.relative_to(ROOT)}")
    print("Checking new code imports cleanly...")
    res = subprocess.run([str(VENV_PY), "-c", "import app.main"], cwd=BACKEND, capture_output=True,
                         env={**os.environ, "PYTHONPATH": "."})
    if res.returncode:
        raise Stop("Import failed - NOT restarting (the old backend keeps running). "
                   "Run: cd backend && PYTHONPATH=. .venv/bin/python -c 'import app.main'")
    old = set(listeners(PORTS["backend"]))
    os.kill(pid, signal.SIGUSR1)
    for _ in range(90):
        time.sleep(1)
        new = set(listeners(PORTS["backend"]))
        if new and not new & old:
            print("Backend is up again.")
            return
    raise Stop("The backend did not come back within 90s - see backend/logs/alphaneuron.log")


# ── moving to another Mac ────────────────────────────────────────────────────
def pack(with_secrets=True):
    """Zip without installed packages (they only work where they were installed), logs, backups or caches."""
    skip = [".venv", "node_modules", ".venv.old", "node_modules.old", "/alphaneuron_report.txt", "__pycache__", ".pytest_cache", ".DS_Store", "*.tsbuildinfo", "*.db",
            "*.db-wal", "*.db-shm", "/.app.pid", "/backend/logs", "/backend/data/backups", "/frontend/dist",
            "/ui_tests/output", "/ext_agent_work_done"]
    if not with_secrets:
        skip += [".env", ".env.local", "*.bak", "tradebook*.csv", "/backend/data/tradebooks",
                 "/backend/data/tax_statements"]
    out = ROOT.parent / f"AlphaNeuron_transfer_{datetime.now():%Y%m%d_%H%M%S}.zip"
    previous = os.umask(0o077)  # the file holds private data
    try:
        with tempfile.TemporaryDirectory() as staging:
            target = Path(staging) / ROOT.name
            print("Copying the project...", flush=True)
            run(["rsync", "-a", *[f"--exclude={p}" for p in skip], f"{ROOT}/", f"{target}/"])
            if DB.is_file():
                print("Making a safe copy of the database...", flush=True)
                (target / "backend" / "data").mkdir(parents=True, exist_ok=True)
                copy_database(target / "backend" / "data" / "portfolio.db")
            print("Zipping...", flush=True)
            run(["zip", "-qryX", out, ROOT.name], cwd=staging)
    finally:
        os.umask(previous)
    print(f"\nReady: {out} ({out.stat().st_size / 1e6:.0f} MB)")
    print("It holds your trades and broker login token" + (", keys and tradebooks" if with_secrets else "")
          + ". Keep it private; delete it after moving.")
    print("On the other Mac: unzip, open Terminal in the folder, run   python3 start.py")
    print("Run the app on one Mac only, or both will send Telegram messages.")


def logs(args):
    hours = next((a for a in args if a.isdigit()), "24")
    rest = [a for a in args if not a.isdigit()]
    return subprocess.run([str(VENV_PY), "-m", "app.services.log_summary", "--hours", hours, *rest],
                          cwd=BACKEND, env={**os.environ, "PYTHONPATH": "."}).returncode


def leave_app_venv():
    """A terminal may have backend/.venv switched on (VS Code does that). Never pick that Python to
    rebuild the very folder it lives in."""
    inside = str(VENV / "bin")
    os.environ["PATH"] = os.pathsep.join(p for p in os.environ.get("PATH", "").split(os.pathsep) if p != inside)


def main(argv):
    leave_app_venv()
    command, args = (argv[0], argv[1:]) if argv else ("start", [])
    known = {"start": set(), "stop": set(), "check": set(), "restart": {"--backup"}, "setup": {"--fresh"}, "report": set(),
             "pack": {"--no-secrets"}, "logs": None}
    if command not in known or (known[command] is not None and set(args) - known[command]):
        print(__doc__.split("Helpers in tools/")[0].strip())
        return 0 if command in ("help", "-h", "--help") else 64
    try:
        if command == "start":
            start()
        elif command == "stop":
            stop()
        elif command == "check":
            return check()
        elif command == "restart":
            restart(backup="--backup" in args)
        elif command == "setup":
            fresh_setup() if "--fresh" in args else setup()
            print("\nDone. Start the app:  python3 start.py")
        elif command == "report":
            report()
        elif command == "pack":
            pack(with_secrets="--no-secrets" not in args)
        else:
            return logs(args)
    except Stop as problem:
        print(f"  \033[31m✗\033[0m {problem}")
        if command in ("start", "setup"):
            print("    Fix that and run it again - it carries on with whatever is still missing.")
            print("    Still stuck: python3 start.py report")
        return 1
    except KeyboardInterrupt:
        return 130
    except Exception:
        traceback.print_exc()
        print(f"  \033[31m✗\033[0m Unexpected problem in '{command}' (details above).")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
