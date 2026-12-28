"""GovInfo, the official publisher of the United States: laws, codes, bills, reports and hearings of the Congress, reports of its auditor (GAO) and
decisions of federal courts, by the words of their whole text. What the Federal Register publishes is left to its own source. The service gives no
passage of what it finds, and a hearing of 300 pages holds any four words: the first two, which name the subject, are asked for near each other,
and those with them in their title come first. The interface of the Congress itself, api.congress.gov, has no search by words."""

from __future__ import annotations

import re

import apis
import connect

KEY = ("header", "X-Api-Key")
KEY_ENV = "DATA_GOV_API_KEY"
WORD_COUNTS = (4, 2)
# Words between the first two.
NEAR = 5
KINDS = {"PLAW": "law of the Congress", "STATUTE": "Statutes at Large, laws of the Congress and acts of the President",
         "USCODE": "United States Code, the laws in force",
         "CFR": "Code of Federal Regulations, the rules in force", "BILLS": "bill", "CRPT": "report of a committee of the Congress",
         "CHRG": "hearing of the Congress, what each one said there", "CPRT": "document of a committee of the Congress",
         "GAOREPORTS": "report of the auditor of the Congress (GAO)", "USCOURTS": "decision of a federal court"}
COURTS = "USCOURTS"
# Kinds read in their file: that of the rules has no page of text, whatever the answer says.
IN_A_FILE = ("CFR", "STATUTE")
STAGES = {"ih": "as introduced", "is": "as introduced", "rh": "as reported by a committee", "rs": "as reported by a committee",
          "eh": "as passed by the House", "es": "as passed by the Senate", "enr": "as passed by both chambers"}
PAGE = "https://www.govinfo.gov/content/pkg/%s/%s/%s.%s"
_ID = re.compile(r"[A-Za-z0-9_-]{4,120}\Z")
_BILL = re.compile(r"(BILLS-[0-9]+[a-z]+[0-9]+)([a-z]+)[0-9]*\Z")
_COUNTRY = re.compile(r"\bU\.S\.(?:A\.)?|\bUSA?\b|\b(?i:United States(?: of America)?)\b")
_RULE = re.compile(r"CFR-[0-9]+-title([0-9]+)-vol[0-9]+-sec([0-9]+)-([0-9a-zA-Z-]+)\Z")
_YEAR = re.compile(r"(?:19|20)[0-9]{2}\Z")


def search(ask, query: str, n: int):
    if not ask.client.env.has_env(KEY_ENV):
        raise connect.Stop(apis._result("no-key"))
    asked = _words(query)
    if not asked:
        return
    others = " or ".join(kind for kind in KINDS if kind != COURTS)
    for kinds, most in ((others, n - n // 3), (COURTS, n // 3)):
        found: dict = {}
        # Fewer words only when all of them give little.
        for count in dict.fromkeys(min(count, len(asked)) for count in WORD_COUNTS) if most else ():
            if len(found) > most // 2:
                break
            text = "collection:(%s) and %s" % (kinds, _near(asked[:count]))
            answer = ask("search", post={"query": text, "pageSize": 4 * n, "offsetMark": "*", "sorts": [{"field": "score", "sortOrder": "DESC"}]})
            for row in connect.rows(answer, "results"):
                for key, item in _document(row):
                    if key not in found or _BILL.match(row["packageId"]) and item["date"] > found[key]["date"]:
                        found[key] = item
        yield from sorted(found.values(), key=lambda item: -connect.shared(asked[:2], item["title"]))[:most]


def _words(query: str) -> list:
    """The words of the subject, and the numbers, which name a section or a form; not a year, nor the country, which all of it is of."""
    query = _COUNTRY.sub(" ", query)
    kept = {part for word in connect.subject(query) for part in re.findall(r"[^\W_]+", word.casefold())} - {"adj"}
    return [part for part in dict.fromkeys(re.findall(r"[^\W_]+", query.casefold())) if part in kept or part.isdigit() and not _YEAR.match(part)]


def _near(words: list) -> str:
    return " and ".join(["(%s)" % (" near/%d " % NEAR).join(words[:2]), *words[2:]])


def _document(row: dict) -> list:
    """What tells a document from the others, and its item: of a bill one text, the last; of a case, and of what has one title, the first found.
    Nothing for a row of another form."""
    kind, package, part = row.get("collectionCode"), row.get("packageId"), row.get("granuleId")
    title, day, links = row.get("title"), row.get("dateIssued"), row.get("download")
    name = part or package
    if not (kind in KINDS and isinstance(title, str) and isinstance(day, str) and isinstance(links, dict)
            and all(isinstance(one, str) and _ID.match(one) for one in (package, name))):
        return []
    form = ("html", "htm") if "txtLink" in links and kind not in IN_A_FILE else ("pdf", "pdf")
    bill = _BILL.match(package)
    rule = _RULE.match(name)
    said = [KINDS[kind], STAGES.get(bill.group(2), "") if bill else "", name]
    return [(bill.group(1) if bill else kind + title.casefold(),
             connect.item(url=PAGE % (package, form[0], name, form[1]), day=day, description=", ".join(filter(None, said)),
                          title="%s CFR %s.%s, %s" % (*rule.groups(), title) if rule else title))]
