"""Tests of program/lib/source_clinical_trials.py. Every trial here is invented."""

from __future__ import annotations

from support.source_case import SourceCase


def trial(number: int, title: str, summary: str = "It is measured.", *, results: bool = False, **sections) -> dict:
    return {"protocolSection": dict({
        "identificationModule": {"nctId": "NCT%08d" % number, "briefTitle": title},
        "statusModule": {"overallStatus": "ACTIVE_NOT_RECRUITING", "startDateStruct": {"date": "2031-02"},
                         "completionDateStruct": {"date": "2032-05-01"}, "lastUpdatePostDateStruct": {"date": "2031-03-04"}},
        "sponsorCollaboratorsModule": {"leadSponsor": {"class": "INDUSTRY"}},
        "descriptionModule": {"briefSummary": summary}, "conditionsModule": {"conditions": ["Reef cough"]},
        "designModule": {"phases": ["PHASE2"], "enrollmentInfo": {"count": 40}},
        "armsInterventionsModule": {"interventions": [{"name": "Brellin syrup"}]}}, **sections), "hasResults": results}


class TestClinicalTrials(SourceCase):
    ID = "clinical-trials"
    QUERY = "brellin syrup cough"

    def found(self, *rows: object, query: str = QUERY) -> list[str]:
        self.use(self.source)
        self.answer("studies", {"studies": list(rows)})
        return [row["url"][-1] for row in self.ask(query).items]

    def test_a_trial_is_told_with_its_state_its_dates_and_its_summary(self):
        self.answer("studies", {"studies": [trial(1, "A syrup", "It is\n\nmeasured.", results=True)]})
        row = self.ask(self.QUERY).items[0]
        self.assertEqual((row["url"], row["title"], row["date"], row["description"]), (
            "https://clinicaltrials.gov/api/v2/studies/NCT00000001", "A syrup", "2031-03-04",
            "trial active not recruiting, RESULTS POSTED, 2031-02 to 2032-05-01, phase2, 40 people, sponsor: industry. It is measured."))

    def test_what_was_only_planned_is_told_so(self):
        plan = trial(1, "A syrup")
        plan["protocolSection"]["statusModule"]["completionDateStruct"]["type"] = plan["protocolSection"]["designModule"]["enrollmentInfo"]["type"] = "ESTIMATED"
        self.answer("studies", {"studies": [plan]})
        self.assertIn("2031-02 to 2032-05-01 (planned end), phase2, 40 people planned,", self.ask(self.QUERY).items[0]["description"])

    def test_only_the_fields_in_use_are_asked_for(self):
        self.answer("studies", {"studies": []})
        self.ask("does brellin syrup help with a cough at night in winter")
        sent = self.sent("studies")
        self.assertEqual([row["query.term"][0] for row in sent], ["brellin syrup cough night winter", "brellin syrup cough", "brellin syrup"])
        self.assertEqual((sent[0]["sort"], sent[0]["pageSize"]), (["@relevance"], ["30"]))
        self.assertIn("BriefSummary", sent[0]["fields"][0].split(","))
        self.assertNotIn("LeadSponsorName", sent[0]["fields"][0])

    def test_a_trial_on_something_else_is_dropped(self):
        other = trial(2, "Sleep", conditionsModule={"conditions": ["Insomnia"]}, armsInterventionsModule={"interventions": [{"name": "Syrup"}]})
        self.assertEqual(self.found(other, trial(1, "A syrup")), ["1"])

    def test_a_trial_with_little_said_is_given(self):
        bare = {"protocolSection": {"identificationModule": {"nctId": "NCT00000003", "briefTitle": "Brellin syrup"},
                                    "statusModule": {"overallStatus": "UNKNOWN"}}}
        self.answer("studies", {"studies": [bare]})
        self.assertEqual(self.ask(self.QUERY).items[0]["description"],
                         "trial whose state its sponsor stopped updating, no results posted, not said to not said, ? people, sponsor: not said.")

    def test_a_row_of_another_form_costs_only_itself(self):
        odd = [trial(2, "A syrup", **{name: 7}) for name in ("identificationModule", "statusModule", "designModule", "conditionsModule")]
        self.assertEqual(self.found(*odd, 7, {}, trial(1, "A syrup")), ["1"])

    def test_an_answer_of_another_form_is_not_no_results(self):
        self.answer("studies", {"results": []})
        self.assertEqual(self.ask(self.QUERY).outcome, "invalid-body")
