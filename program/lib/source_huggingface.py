"""Hugging Face: datasets, and models when the query names one. The search looks for its text in the names alone, so it is
asked two neighbouring words of the query at a time. Anybody uploads there, copies and invented data too, so only what
others use stays: many downloads or some likes, one copy of a name and two repositories of an owner at most. A card is
written by the user who uploaded the files."""

from __future__ import annotations

import re

import connect

MAX_PAIRS = 3
MIN_DOWNLOADS = 1000
MIN_LIKES = 5
MAX_OF_OWNER = 2
MODEL_WORDS = frozenset(("bert", "checkpoint", "checkpoints", "embeddings", "gguf", "llm", "llms", "model", "models",
                         "transformer", "weights"))
ADDRESS = {"datasets": "https://huggingface.co/datasets/", "models": "https://huggingface.co/"}
_NAME = re.compile(r"([A-Za-z0-9_][\w.-]{0,95})/([\w.-]{1,96})\Z", re.ASCII)


def search(ask, query: str, n: int):
    asked = [word.casefold() for word in connect.words(query)]
    kinds = ("models", "datasets") if MODEL_WORDS.intersection(asked) else ("datasets",)
    asked = [word for word in asked if word not in MODEL_WORDS and word not in ("data", "dataset", "datasets")] or asked
    pairs = [" ".join(asked[at:at + 2]) for at in range(max(1, len(asked) - 1))][:MAX_PAIRS]
    for kind in kinds:
        left, names, owners = max(1, n // len(kinds)), set(), {}
        for pair in pairs:
            for row in connect.rows(ask(kind, {"search": pair, "sort": "downloads", "limit": 20})):
                match = _NAME.match(row["id"]) if isinstance(row.get("id"), str) else None
                if match is None or not _used(row) or left <= 0:
                    continue
                owner, name = match.groups()
                if name.casefold() not in names and owners.get(owner, 0) < MAX_OF_OWNER:
                    left -= 1
                    names.add(name.casefold())
                    owners[owner] = owners.get(owner, 0) + 1
                    yield connect.item(url=ADDRESS[kind] + row["id"], title=row["id"], description=_facts(kind, row),
                                       day=row.get("lastModified") or row.get("createdAt"))
            if left <= 0:
                break


def _number(row: dict, name: str) -> int:
    return row[name] if type(row.get(name)) is int else 0


def _used(row: dict) -> bool:
    return row.get("private") is not True and (
        _number(row, "downloads") >= MIN_DOWNLOADS or _number(row, "likes") >= MIN_LIKES)


def _facts(kind: str, row: dict) -> str:
    tags = [tag for tag in row["tags"] if isinstance(tag, str)] if isinstance(row.get("tags"), list) else []
    licence = next((tag[len("license:"):] for tag in tags if tag.startswith("license:")), "not stated")
    return "%s of a user, downloads: %d, likes: %d, licence: %s%s" % (
        kind[:-1], _number(row, "downloads"), _number(row, "likes"), licence,
        ", asks for a login" if row.get("gated") not in (None, False) else "")
