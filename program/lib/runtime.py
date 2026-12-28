"""The process environment as one object (clock, environment, sleep, processes).

Commands reach the outside world only through an Env, so a test can replace it.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from typing import TextIO

import codes

STAMP = "%Y-%m-%dT%H:%M:%SZ"
_STAMP_SHAPE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z\Z")
_PROGRAM = re.compile(r"^[A-Za-z0-9._+-]{1,64}\Z")
_ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}\Z")

# Environment given to child processes: no secrets, no proxy settings, no bytecode.
_CHILD_PATH_DEFAULT = "/usr/local/bin:/usr/bin:/bin"


def format_stamp(dt: datetime) -> str:
    """Format an aware datetime as a UTC stamp with seconds; a naive datetime is refused."""
    if not isinstance(dt, datetime) or dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("aware datetime required")
    return dt.astimezone(timezone.utc).strftime(STAMP)


def parse_stamp(s: str) -> datetime:
    """Parse a UTC stamp of the one format; anything else raises ValueError."""
    if not isinstance(s, str) or _STAMP_SHAPE.match(s) is None:
        raise ValueError("not a stamp")
    return datetime.strptime(s, STAMP).replace(tzinfo=timezone.utc)


class Env:
    """The production environment: real clock, real environment variables, real processes."""

    def __init__(self, project: str, home: str, version: str, stdout: TextIO) -> None:
        self.project = project
        self.home = home
        self.version = version
        self.stdout = stdout

    def now(self) -> datetime:
        return datetime.now(timezone.utc)

    def stamp(self) -> str:
        return format_stamp(self.now())

    def monotonic(self) -> float:
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        if seconds > 0:
            time.sleep(seconds)

    def has_env(self, name: str) -> bool:
        """Presence only: set and not empty. The value is never returned. A key that the terminal gives empty is switched off."""
        _check_env_name(name)
        return bool(os.environ[name] if name in os.environ else name in codes.SECRETS and _kept_key(name))

    def secret(self, name: str) -> str | None:
        """The value of a secret variable; only the network module may call this."""
        if name not in codes.SECRETS:
            raise ValueError("not a secret variable")
        return (os.environ[name] or None) if name in os.environ else _kept_key(name)

    def setting(self, name: str) -> str | None:
        """The value of a non-secret variable listed in codes.SETTINGS."""
        if name not in codes.SETTINGS:
            raise ValueError("not a readable setting")
        return os.environ.get(name) or None

    def which(self, program: str) -> str | None:
        if not isinstance(program, str) or _PROGRAM.match(program) is None:
            return None
        return shutil.which(program)

    def run_process(self, argv: list[str], *, stdin: bytes = b"", timeout: float, max_output: int,
                    cwd: str | None = None) -> tuple[int, bytes]:
        """Run a program without a shell and return (status, stdout).

        Status is -1 when the program cannot start, runs past the timeout, or prints more than
        max_output bytes; in the last two cases it is killed and the output read so far, cut at
        max_output, is returned. Stderr is discarded. The child gets a minimal environment.
        """
        if not argv or not all(isinstance(a, str) for a in argv):
            return -1, b""
        child_env = _child_env()
        try:
            proc = subprocess.Popen(list(argv), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, cwd=cwd, env=child_env, close_fds=True,
                                    shell=False)
        except (OSError, ValueError):
            return -1, b""
        chunks: list[bytes] = []
        state = {"size": 0, "over": False}

        def reader() -> None:
            stream = proc.stdout
            while True:
                try:
                    data = stream.read1(65536) if hasattr(stream, "read1") else stream.read(65536)
                except (OSError, ValueError):
                    break
                if not data:
                    break
                room = max_output - state["size"]
                if len(data) > room:
                    chunks.append(data[:max(room, 0)])
                    state["size"] = max_output
                    state["over"] = True
                    try:
                        proc.kill()
                    except OSError:
                        pass
                    break
                chunks.append(data)
                state["size"] += len(data)

        def writer() -> None:
            try:
                if stdin:
                    proc.stdin.write(stdin)
            except (OSError, ValueError):
                pass
            finally:
                try:
                    proc.stdin.close()
                except (OSError, ValueError):
                    pass

        threads = [threading.Thread(target=reader, daemon=True), threading.Thread(target=writer, daemon=True)]
        for t in threads:
            t.start()
        timed_out = False
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            try:
                proc.kill()
            except OSError:
                pass
            proc.wait()
        for t in threads:
            t.join(timeout=5)
        try:
            proc.stdout.close()
        except (OSError, ValueError):
            pass
        output = b"".join(chunks)
        if timed_out or state["over"]:
            return -1, output[:max_output]
        return proc.returncode, output

    def start_service(self, argv: list[str]) -> bool:
        """Start a program that goes on after this command ends, without a shell; True when it started.

        It gets the minimal environment of run_process, no input, and a session of its own; its output is discarded.
        Nothing here waits for it or stops it.
        """
        if not argv or not all(isinstance(a, str) for a in argv):
            return False
        try:
            proc = subprocess.Popen(list(argv), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, cwd="/", env=_child_env(), close_fds=True,
                                    shell=False, start_new_session=True)
        except (OSError, ValueError):
            return False
        # Collects its end if it comes while this command still runs.
        threading.Thread(target=proc.wait, daemon=True).start()
        return True


_KEY = re.compile(r"[\x21-\x7e]{8,1024}\Z")            # what net.py sends


def _kept_key(name: str) -> str | None:
    """A key of the file of keys: lines NAME=value, as a terminal takes them. A file that other users can read counts as none, and so does a
    value that cannot be a key."""
    try:
        with open(os.path.expanduser(codes.KEYS_FILE), encoding="utf-8") as handle:
            if os.fstat(handle.fileno()).st_mode & 0o077:
                return None
            for line in handle:
                left, _, value = line.partition("=")
                if left.strip().removeprefix("export ").strip() == name:
                    value = (value.split() or [""])[0].strip("\"'")
                    return value if _KEY.match(value) else None
            return None
    except (OSError, ValueError):
        return None


def _child_env() -> dict[str, str]:
    """The minimal environment of a child process: no secret, no setting."""
    return {
        "PATH": os.environ.get("PATH") or _CHILD_PATH_DEFAULT,
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
    }


def _check_env_name(name: str) -> None:
    if not isinstance(name, str) or _ENV_NAME.match(name) is None:
        raise ValueError("bad variable name")


def production_env() -> Env:
    """The Env of a real run: the project is the working directory, home the parent of this folder."""
    project = os.path.realpath(os.getcwd())
    home = os.path.realpath(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
    with open(os.path.join(home, "version.txt"), "r", encoding="utf-8") as handle:
        version = handle.read(256).strip()
    return Env(project, home, version, sys.stdout)
