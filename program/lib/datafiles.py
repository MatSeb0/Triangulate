"""Read the data files of the program: program/data/<name>.json. Each is one JSON object whose first key is "version" (a string)."""

from __future__ import annotations

import copy
import json
import os
import re

# A data file larger than this is refused: none is ever this large.
MAX_BYTES = 4 * 1024 * 1024

_NAME = re.compile(r"^[a-z][a-z0-9-]{0,39}\Z")

# Parsed data files, kept per process and keyed by (real path of the program, name).
_CACHE: dict[tuple[str, str], object] = {}


class DataError(ValueError):
    """A data file is missing, unreadable or not in its required shape."""


def _reject_constant(token: str) -> object:
    raise ValueError("non-finite number " + token)


def _no_duplicates(pairs: list[tuple[str, object]]) -> dict:
    result: dict = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def _parse(raw: bytes) -> object:
    text = raw.decode("utf-8")
    return json.loads(text, object_pairs_hook=_no_duplicates, parse_constant=_reject_constant)


def _read(path: str, name: str) -> object:
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_BYTES + 1)
    except OSError as exc:
        raise DataError("data file unreadable: " + name) from exc
    if len(raw) > MAX_BYTES:
        raise DataError("data file too large: " + name)
    try:
        value = _parse(raw)
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise DataError("data file is not valid JSON: " + name) from exc
    if not isinstance(value, dict):
        raise DataError("data file is not an object: " + name)
    keys = list(value)
    if not keys or keys[0] != "version" or not isinstance(value["version"], str) or not value["version"]:
        raise DataError("data file lacks a leading version string: " + name)
    return value


def _check_name(name: object) -> str:
    if not isinstance(name, str) or not _NAME.match(name):
        raise DataError("invalid data file name")
    return name


def load(name: str, *, home: str) -> object:
    """The parsed content of <home>/data/<name>.json; a fresh copy on every call."""
    _check_name(name)
    if not isinstance(home, str) or not home:
        raise DataError("invalid folder")
    root = os.path.realpath(home)
    key = (root, name)
    if key not in _CACHE:
        _CACHE[key] = _read(os.path.join(root, "data", name + ".json"), name)
    return copy.deepcopy(_CACHE[key])
