"""NHTSA, the office of road safety of the United States: complaints of owners about the faults of their cars, in their words. The service
does not search by words: it gives every complaint about one model of one year, and wants the model as it writes it. So the query has to
say the year, the make and the model; the models of that make and year are asked first, and of the complaints those stay that hold the
other words, the fault. They are what owners tell: the office did not check them."""

from __future__ import annotations

import re

import connect

# A model may be listed in several forms, as a sedan and a hatchback. Each one is a request that may take half a minute.
MAX_MODELS = 2
MOST = 12_000_000        # a car known for its faults has some thousands of complaints, near a thousand bytes each, and they come all together
# Makes whose name is also a common word: such a query says too that it is on a car.
_COMMON = frozenset(("genesis", "lincoln", "lotus", "lucid", "mercury", "mini", "ram", "saturn", "smart", "triumph"))
_CAR = re.compile(r"\b(?:cars?|vehicles?|trucks?|pickups?|suvs?|sedans?|coupes?|motorcycles?|cooper|countryman|clubman|fortwo|forfour|promaster|navigator|"
                  r"aviator|corsair|nautilus|continental|town car|air|gravity|emira|evora|elise|bonneville|g[789]0|gv[678]0|[1-5]500)\b", re.IGNORECASE)
PAGE = "https://api.nhtsa.gov/complaints/odinumber?odinumber=%d"
_YEAR = re.compile(r"(?<![0-9])(?:19[5-9][0-9]|20[0-4][0-9])(?![0-9])")
_DAY = re.compile(r"([0-9]{2})/([0-9]{2})/([0-9]{4})\Z")
# The makes, as the service writes them, by their letters and figures alone.
MAKES = {re.sub(r"\W", "", name).casefold(): name for name in (
    "ACURA,ALFA ROMEO,ASTON MARTIN,AUDI,BENTLEY,BMW,BUICK,CADILLAC,CHEVROLET,CHRYSLER,DAEWOO,DODGE,DUCATI,FERRARI,FIAT,FISKER,FORD,FREIGHTLINER,"
    "GENESIS,GMC,HARLEY-DAVIDSON,HONDA,HUMMER,HYUNDAI,INFINITI,ISUZU,JAGUAR,JEEP,KAWASAKI,KIA,LAMBORGHINI,LAND ROVER,LEXUS,LINCOLN,LOTUS,LUCID,"
    "MASERATI,MAZDA,MERCEDES-BENZ,MERCURY,MINI,MITSUBISHI,NISSAN,OLDSMOBILE,PLYMOUTH,POLESTAR,PONTIAC,PORSCHE,RAM,RIVIAN,SAAB,SATURN,SCION,"
    "SMART,SUBARU,SUZUKI,TESLA,TOYOTA,TRIUMPH,VOLKSWAGEN,VOLVO,YAMAHA").split(",")}
MAKES.update(chevy="CHEVROLET", mercedes="MERCEDES-BENZ", vw="VOLKSWAGEN")
# Words that say that something is wrong and not what.
_ASKED_FOR = frozenset("car cars complaint complaints defect failure fault faults issue issues nhtsa owner owners problem problems vehicle".split())


def wants(query: str) -> bool:
    make = _make(query)
    return _YEAR.search(query) is not None and make is not None and (make not in _COMMON or _CAR.search(query) is not None)


def search(ask, query: str, n: int):
    year, make = _YEAR.search(query).group(), _make(query)
    listed = connect.rows(ask("models", {"modelYear": year, "make": MAKES[make], "issueType": "c"}), "results")
    seen: set = set()
    for model in _models(query, [row["model"] for row in listed if isinstance(row.get("model"), str)]):
        named = {make, *_parts(MAKES[make]), *_parts(model), *map(_letters, model.split())}
        asked = [word.casefold() for word in connect.words(query) if word.casefold() not in _ASKED_FOR and word in connect.subject(query)
                 and _letters(word) not in named and not set(_parts(word)) <= named]
        answer = ask("complaints", {"make": MAKES[make], "model": model, "modelYear": year}, most=MOST)
        found = filter(None, (_complaint(row, "%s %s %s" % (year, MAKES[make], model), asked) for row in _all(answer)))
        for _shared, item in sorted(found, key=lambda pair: -pair[0]):
            if item["url"] not in seen:
                seen.add(item["url"])
                yield item
        if len(seen) >= n:
            break


def _all(answer: dict) -> list:
    """Every complaint: a model may have a thousand, the last first, and the fault asked for may be in the old ones."""
    listed = answer["results"]
    if not isinstance(listed, list):
        raise TypeError("not a list")
    return [row for at in range(0, len(listed), connect.MAX_ROWS) for row in connect.rows(listed[at:at + connect.MAX_ROWS])]


def _letters(text: str) -> str:
    return re.sub(r"[\W_]", "", text.casefold())


def _parts(text: str) -> list:
    return re.findall(r"[^\W_]+", text.casefold())


def _names(query: str) -> list:
    """The words of a query, and each two together, since people write F-150, F 150 and F150."""
    parts = _parts(query)
    return [name for at, part in enumerate(parts) for name in ("".join(parts[at:at + 2]), part)]


def _make(query: str) -> str | None:
    return next((name for name in _names(query) if name in MAKES), None)


def _models(query: str, listed: list) -> list:
    """The models that the query names, those with most of its words, and among them the shortest names first."""
    names = set(_names(query))
    held = {model: sum(_letters(word) in names for word in model.split()) for model in listed
            if model.split() and _letters(model.split()[0]) in names}
    best = [model for model in held if held[model] == max(held.values())]
    return sorted(best, key=lambda model: len(model.split()))[:MAX_MODELS]


def _complaint(row: dict, car: str, asked: list) -> tuple | None:
    """How many of the words asked a complaint holds, and the item; None for one that is not on them or has another form."""
    try:
        text, parts, day = row["summary"], row["components"], _DAY.match(row["dateComplaintFiled"])
        shared = connect.shared(asked, text + " " + parts)
        if shared < (len(asked) + 1) // 2 or type(row["odiNumber"]) is not int:
            return None
        return shared, connect.item(url=PAGE % row["odiNumber"], title="%s: %s" % (car, parts),
                                    day="%s-%s-%s" % (day[3], day[1], day[2]) if day else None,
                                    description="complaint of an owner, not checked. " + connect.passage(text, asked))
    except (KeyError, TypeError):
        return None
