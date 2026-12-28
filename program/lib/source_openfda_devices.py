"""openFDA, reports of faults of medical devices that the FDA of the United States received (its base MAUDE), with what the person or the
maker tells. They are reports: none proves that the device caused what it tells. First those that people send by themselves, and then all,
where the makers send the same words by the thousand, so that one text is given once. The page of MAUDE is drawn by a script: the address
given is that of the one report in the interface."""

from __future__ import annotations

import re

import connect

WORD_COUNTS = (4, 3, 2)
NAMES = ("device.brand_name", "device.generic_name")
TEXT = "mdr_text.text"
# Reports that patients, those who care for them and doctors send, not the makers.
BY_PEOPLE = ' AND report_source_code:"Voluntary report"'
PAGE = "https://api.fda.gov/device/event.json?search=mdr_report_key:"
# Letters of a text that tell that two reports are the same.
SAME = 80


def search(ask, query: str, n: int):
    asked = list(dict.fromkeys(part for word in connect.subject(query) for part in re.findall(r"[^\W_]+", word.casefold())))
    seen: set = set()
    for text in connect.shorter(" ".join(asked), WORD_COUNTS):
        for who in (BY_PEOPLE, ""):
            found = filter(None, (_report(row, asked) for row in _reports(ask, _asked(text.split()) + who)))
            # The order of the service, the last first, stays among equals.
            for _shared, marks, item in sorted(found, key=lambda one: -one[0]):
                if seen.isdisjoint(marks):
                    seen.update(marks)
                    yield item
            if len(seen) >= 2 * n:
                return


def _asked(words: list) -> str:
    """Every word, in the name of the device or in what is told, and one of the first two in the name. A star takes its other endings."""
    stems = [word[:-1] if len(word) > 4 and word.endswith("s") else word for word in words]
    ends = [word + "*" if len(word) > 3 else word for word in stems]
    every = ["(%s)" % " OR ".join("%s:%s" % (field, end) for field in (*NAMES, TEXT)) for end in ends]
    return " AND ".join(every + ["(%s)" % " OR ".join("%s:%s" % (field, end) for end in ends[:2] for field in NAMES)])


def _reports(ask, asked: str) -> list:
    try:
        return connect.rows(ask("events", {"search": asked, "limit": 25, "sort": "date_received:desc"}), "results")
    except connect.Stop as stop:
        # The service says with a 404 that nothing holds the words.
        if stop.result.outcome == "not-found" and b"No matches found" in (ask.answered.body or b""):
            return []
        raise


def _report(row: dict, asked: list) -> tuple | None:
    """How many of the words asked a report holds, what tells it from the others, and the item; None for one without words of its own or of another form."""
    try:
        key, day, device = row["mdr_report_key"], row["date_received"], row["device"][0]
        texts = sorted(row["mdr_text"], key=lambda part: not part["text_type_code"].startswith("Description"))
        told = " ".join(texts[0]["text"].replace("\\", " ").split())
        name = device.get("brand_name") or device["generic_name"]
        shared = connect.shared(asked, "%s %s %s" % (name, device.get("generic_name"), told))
        if not told or re.match(r"[0-9]{1,12}\Z", key) is None or shared < min(2, len(asked)):
            return None
        return shared, {key, told[:SAME].casefold()}, connect.item(
            url=PAGE + key, title=", ".join(filter(None, (name, device.get("manufacturer_d_name")))), day="-".join((day[:4], day[4:6], day[6:])),
            description="%s, not proof of the cause, event: %s. %s" % (
                row["report_source_code"].lower(), row.get("event_type"), connect.passage(told, asked)))
    except (AttributeError, IndexError, KeyError, TypeError):
        return None
