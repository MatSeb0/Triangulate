"""FakeEnv: the test double of runtime.Env, with a clock the test moves and scripted processes.

How a test uses it: OfflineCase builds one as self.env. Move time with env.advance(seconds); set an
environment variable with env.set_env(name, value) (None removes it); make a program visible to which()
with env.programs[name] = path; script processes with env.process_handler = f(argv, stdin, timeout,
max_output, cwd) -> (status, bytes); start_service() does what env.service_handler = f(argv) -> bool
says. Calls are recorded in env.slept, env.processes and env.services. stdout is a
StringIO that run_cmd replaces before each command.
"""

from __future__ import annotations

import io
import os
from datetime import datetime, timedelta, timezone

import codes
import runtime


class FakeEnv:
    """Same attributes and methods as runtime.Env; nothing touches the real clock, environment or processes."""

    def __init__(self, project: str, home: str, *, start: str = "2026-01-15T10:00:00Z",
                 version: str | None = None) -> None:
        self.project = project
        self.home = home
        if version is None:
            try:
                with open(os.path.join(home, "version.txt"), "r", encoding="utf-8") as handle:
                    version = handle.read(256).strip()
            except OSError:
                version = "0.0.0"
        self.version = version
        self.stdout = io.StringIO()
        self._now = runtime.parse_stamp(start)
        self._mono = 1000.0
        self.environ: dict[str, str] = {}
        self.programs: dict[str, str] = {}
        self.slept: list[float] = []
        self.processes: list[dict] = []
        self.process_handler = None
        self.services: list[list[str]] = []
        self.service_handler = None

    # clock
    def now(self) -> datetime:
        return self._now

    def stamp(self) -> str:
        return runtime.format_stamp(self._now)

    def monotonic(self) -> float:
        return self._mono

    def advance(self, seconds: float) -> None:
        """Move the wall clock and the monotonic clock forward together."""
        self._now = self._now + timedelta(seconds=seconds)
        self._mono += seconds

    def sleep(self, seconds: float) -> None:
        """Recorded, never waited: the clocks advance by the time asked."""
        self.slept.append(seconds)
        if seconds > 0:
            self.advance(seconds)

    # environment
    def set_env(self, name: str, value: str | None) -> None:
        if value is None:
            self.environ.pop(name, None)
        else:
            self.environ[name] = value

    def has_env(self, name: str) -> bool:
        runtime._check_env_name(name)  # same refusal of a malformed name as Env
        return bool(self.environ.get(name))

    def secret(self, name: str) -> str | None:
        if name not in codes.SECRETS:
            raise ValueError("not a secret variable")
        return self.environ.get(name) or None

    def setting(self, name: str) -> str | None:
        if name not in codes.SETTINGS:
            raise ValueError("not a readable setting")
        return self.environ.get(name) or None

    def which(self, program: str) -> str | None:
        return self.programs.get(program)

    def run_process(self, argv: list[str], *, stdin: bytes = b"", timeout: float, max_output: int,
                    cwd: str | None = None) -> tuple[int, bytes]:
        """Recorded; answered by process_handler, or (-1, b"") when none is set.

        As with Env, output beyond max_output is cut at the cap and the status becomes -1.
        """
        self.processes.append({"argv": list(argv), "stdin": stdin, "timeout": timeout,
                               "max_output": max_output, "cwd": cwd})
        if self.process_handler is None:
            return -1, b""
        status, output = self.process_handler(list(argv), stdin, timeout, max_output, cwd)
        if len(output) > max_output:
            return -1, output[:max_output]
        return status, output

    def start_service(self, argv: list[str]) -> bool:
        """Recorded; answered by service_handler, or False when none is set."""
        self.services.append(list(argv))
        return self.service_handler is not None and bool(self.service_handler(list(argv)))


def utc(stamp: str) -> datetime:
    """An aware UTC datetime from a stamp, for assertions."""
    return runtime.parse_stamp(stamp).astimezone(timezone.utc)
