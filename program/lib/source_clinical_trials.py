"""ClinicalTrials.gov, the register of the United States where trials of the whole world are written down before they are done: also those that
never published anything. Its search widens each word to its synonyms and looks in every field, so a trial stays when its title, what it
treats, what it tries or its summary hold two of the words. The address is the record that the interface gives: the pages for people ask for a
check for people."""

from __future__ import annotations

import re

import connect

WORD_COUNTS = (5, 3, 2)
RECORD = "https://clinicaltrials.gov/api/v2/studies/"
FIELDS = ("NCTId", "BriefTitle", "OverallStatus", "StartDate", "CompletionDate", "LastUpdatePostDate", "HasResults", "BriefSummary", "Condition",
          "InterventionName", "LeadSponsorClass", "EnrollmentCount", "EnrollmentType", "CompletionDateType", "Phase")
_ID = re.compile(r"^NCT[0-9]{8}\Z")


def search(ask, query: str, n: int):
    asked = [word.casefold() for word in connect.subject(query)]
    seen: set = set()
    for text in connect.shorter(" ".join(connect.subject(query)), WORD_COUNTS):
        answer = ask("studies", {"query.term": text, "pageSize": 30, "sort": "@relevance", "fields": ",".join(FIELDS)})
        for row in connect.rows(answer, "studies"):
            found = _trial(row, asked)
            if found is not None and found["url"] not in seen:
                seen.add(found["url"])
                yield found
        if len(seen) >= n // 2:
            break


def _trial(row: dict, asked: list) -> dict | None:
    """The item of a trial; None for one that is not on the subject or has another form."""
    try:
        parts = row["protocolSection"]
        code, title = parts["identificationModule"]["nctId"], parts["identificationModule"]["briefTitle"]
        state, design = parts["statusModule"], parts.get("designModule", {})
        summary = " ".join(parts.get("descriptionModule", {}).get("briefSummary", "").split())
        tried = [thing["name"] for thing in parts.get("armsInterventionsModule", {}).get("interventions", [])]
        about = " ".join([title, summary, *tried, *parts.get("conditionsModule", {}).get("conditions", [])])
        if _ID.match(code) is None or connect.shared(asked, about) < min(2, len(asked)):
            return None
        people, ends = design.get("enrollmentInfo", {}), state.get("completionDateStruct", {})
        dates = [state.get(name, {}).get("date", "not said") for name in ("startDateStruct", "completionDateStruct")]
        facts = ["trial " + ("whose state its sponsor stopped updating" if state["overallStatus"] == "UNKNOWN" else state["overallStatus"].lower().replace("_", " ")), "RESULTS POSTED" if row.get("hasResults") is True else "no results posted",
                 "%s to %s" % tuple(dates) + " (planned end)" * (ends.get("type") == "ESTIMATED"), " ".join(phase.lower() for phase in design.get("phases", []) if phase != "NA"),
                 "%s people" % people.get("count", "?") + " planned" * (people.get("type") == "ESTIMATED"),
                 "sponsor: " + parts.get("sponsorCollaboratorsModule", {}).get("leadSponsor", {}).get("class", "not said").lower()]
        return connect.item(url=RECORD + code, title=title, day=state.get("lastUpdatePostDateStruct", {}).get("date"),
                            description="%s. %s" % (", ".join(filter(None, facts)), summary))
    except (AttributeError, KeyError, TypeError):
        return None
