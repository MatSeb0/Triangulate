"""OfflineCase: the base class of the tests, with a folder of its own, a FakeEnv and no network.

In each test, self.folder is a new empty folder, the only place where a test writes; self.env is a FakeEnv. Any real
connection fails the test, and the transport that a test installs with net.install_transport is taken away at its end.
"""

from __future__ import annotations

import os
import re
import shutil
import socket
import sys
import tempfile
import unittest
from unittest import mock

PROGRAM = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))), "program")
if os.path.join(PROGRAM, "lib") not in sys.path:
    sys.path.insert(0, os.path.join(PROGRAM, "lib"))

from support.fake_env import FakeEnv  # noqa: E402


class RealNetworkAttempt(AssertionError):
    """A test tried to open a real network connection."""


class OfflineCase(unittest.TestCase):
    # The connected sources are off; a test of the sources sets this to True.
    CONNECTED = False

    def setUp(self) -> None:
        super().setUp()
        parent = os.path.join(os.path.realpath(os.environ.get("TRIANGULATE_TEST_RUNS") or tempfile.gettempdir()), str(os.getpid()))
        self.folder = os.path.join(parent, re.sub(r"[^A-Za-z0-9._-]", "_", self.id())[-150:])
        shutil.rmtree(self.folder, ignore_errors=True)
        os.makedirs(self.folder, mode=0o700)
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.project = os.path.join(self.folder, "project")
        os.makedirs(self.project, mode=0o700)
        self.env = FakeEnv(self.project, PROGRAM)
        self.network_attempts: list[str] = []
        for owner, name in ((socket.socket, "connect"), (socket.socket, "connect_ex"), (socket.socket, "sendto"), (socket, "create_connection"),
                            (socket, "getaddrinfo"), (socket, "gethostbyname"), (socket, "gethostbyname_ex")):
            self.enterContext(mock.patch.object(owner, name, self.refuse(name)))
        self.enterContext(mock.patch("codes.KEYS_FILE", os.path.join(self.folder, "keys.env")))     # never those of who runs the tests
        if not self.CONNECTED:
            self.enterContext(mock.patch("connect.sources", lambda registry: []))
        self.addCleanup(self.after_test)

    def refuse(self, name: str):
        def refused(*_args, **_kwargs):
            self.network_attempts.append(name)
            raise RealNetworkAttempt("real network use in a test: " + name)
        return refused

    def after_test(self) -> None:
        if "net" in sys.modules:
            sys.modules["net"].reset_transport()
        if self.network_attempts:
            raise RealNetworkAttempt("real network use: " + ", ".join(self.network_attempts))
