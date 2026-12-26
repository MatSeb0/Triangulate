"""The optional search service: its settings, and what start.py forbids. False `searx` modules, no network: python3 -B tests/test_searxng.py"""
import importlib.util
import os
import re
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
FOLDER = os.path.join(os.path.dirname(HERE), "searxng")
ENGINES = {"mwmbl", "openaire"}


def load_start():
    spec = importlib.util.spec_from_file_location("searxng_start", os.path.join(FOLDER, "start.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestSettings(unittest.TestCase):
    def test_this_computer_only_and_no_other_engine(self):
        with open(os.path.join(FOLDER, "settings.yml"), encoding="utf-8") as fh:
            lines = [line.rstrip() for line in fh if line.strip() and not line.lstrip().startswith("#")]
        self.assertEqual([line for line in lines if "bind_address" in line], ['  bind_address: "127.0.0.1"'])
        at = lines.index("    keep_only:") + 1
        kept = [line.strip() for line in lines[at:lines.index("general:")]]
        self.assertEqual(kept, ["- mwmbl"])
        self.assertEqual({m.group(1) for line in lines if (m := re.match(r"  - name: (\S+)$", line))}, ENGINES)
        self.assertEqual(load_start().ALLOWED, ENGINES)


class TestStart(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.base, ignore_errors=True)
        self.addCleanup(os.chdir, os.getcwd())
        for name in ("src", "run"):
            os.makedirs(os.path.join(self.base, name))
        self.enterContext(mock.patch.dict(os.environ))
        self.made = []

    def prepare(self, bind="127.0.0.1", engines=("mwmbl",)):
        """start.prepare() with a false SearXNG; gives the function that makes its clients."""
        def new_client(*_args, **given):
            self.made.append(given)
            return types.SimpleNamespace(headers={"User-Agent": "Mozilla/5.0 Chrome"})
        client = types.SimpleNamespace(DEFAULT_IMPERSONATE="chrome", new_client=new_client)
        network = types.SimpleNamespace(DEFAULT_IMPERSONATE="chrome", new_client=new_client)
        loaded = {name: types.SimpleNamespace(name=name, response=lambda resp: []) for name in engines}
        refused = type("SearxEngineAccessDeniedException", (Exception,), {})
        parts = {"searx": {"get_setting": lambda name: {"server.bind_address": bind}[name], "webapp": "the web module"},
                 "searx.network": {"client": client, "network": network}, "searx.utils": {"searxng_useragent": lambda: "SearXNG/1"},
                 "searx.engines": {"engines": loaded}, "searx.exceptions": {
                     "SearxEngineAccessDeniedException": refused, "SearxEngineCaptchaException": type("Captcha", (refused,), {})},
                 "searx.search": {}, "searx.search.processors": {"PROCESSORS": {}},
                 "searx.search.processors.abstract": {"EngineProcessor": type("EngineProcessor", (), {"handle_exception": None})}}
        modules = {}
        for name, values in parts.items():
            modules[name] = types.ModuleType(name)
            modules[name].__path__ = []
            vars(modules[name]).update(values)
        start = load_start()
        with mock.patch.dict(sys.modules, modules), mock.patch.multiple(
                start, HERE=self.base, RUN=os.path.join(self.base, "run"), REFUSED=os.path.join(self.base, "run", "refused.json")), mock.patch("builtins.print"):
            self.assertEqual(start.prepare(), "the web module")
        self.assertIs(client.new_client, network.new_client)
        self.assertEqual((client.DEFAULT_IMPERSONATE, network.DEFAULT_IMPERSONATE), ("none", "none"))
        return client.new_client

    def test_no_client_looks_like_a_browser(self):
        make = self.prepare()
        for given in ({}, {"impersonate": "none"}, {"impersonate": ""}):
            self.assertEqual(make(**given).headers["User-Agent"], "SearXNG/1")
        self.assertEqual([given["impersonate"] for given in self.made], ["none"] * 3)
        with self.assertRaises(RuntimeError):
            make(impersonate="chrome")
        self.assertEqual(len(self.made), 3)

    def test_another_engine_or_an_open_address_stops_it(self):
        for given, said in (({"engines": ("mwmbl", "google")}, "outside the allowed list"), ({"bind": "0.0.0.0"}, "not bound")):
            with self.subTest(said=said), self.assertRaisesRegex(SystemExit, said):
                self.prepare(**given)


if __name__ == "__main__":
    unittest.main()
