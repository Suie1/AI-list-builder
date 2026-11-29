"""Offline tests: no Salesforce org or API key needed.  Run with:  pytest -q

They check the guardrails, the tools and the agent loop, using stand-ins
for Salesforce and the model.
"""

from types import SimpleNamespace

import pytest

from agent.core import ListBuilderAgent
from agent.guardrails import GuardrailError, build_query, validate_where_clause
from agent.tools import DEFERRED, ToolRunner

# guardrails

GOOD = [
    "Student_Level__c = 'Undergraduate' AND College__c = 'Engineering'",
    "Events_Attended__c INCLUDES ('Fall Open House', 'Homecoming')",
    "College__c IN ('Arts & Sciences', 'ILR') AND Class_Year__c >= 2027",
    "LastName LIKE 'O''Brien%'",
    "NOT (MailingStateCode = 'NY') AND Events_Attended__c = null",
    "College__c = 'Select Committee; DELETE'",  # keywords inside a value are just text
]

BAD = [
    ("", "empty"),
    ("Birthdate = THIS_MONTH", "not a field"),
    ("College__c = 'ILR'; DELETE", "Semicolons"),
    ("Id IN (SELECT ContactId FROM CampaignMember)", "not allowed"),
    ("College__c = 'ILR' LIMIT 50000", "not allowed"),
    ("Account.Name = 'Cornell'", "relationship"),
    ("College__c = 'ILR", "unmatched quote"),
    ("(College__c = 'ILR'", "parentheses"),
    ("College__c = 'ILR' -- comment", "comments"),
    ("HasOptedOutOfEmail = true", "not a field"),
]


@pytest.mark.parametrize("where", GOOD)
def test_valid_filters_pass(where):
    assert validate_where_clause(where)


@pytest.mark.parametrize("where,msg", BAD)
def test_bad_filters_blocked(where, msg):
    with pytest.raises(GuardrailError, match=msg):
        validate_where_clause(where)


def test_opt_out_always_added():
    q = build_query("College__c = 'ILR' OR Student_Level__c != null")
    assert q.endswith("AND HasOptedOutOfEmail = false")
    assert "WHERE (College__c = 'ILR' OR Student_Level__c != null)" in q


# tools, with a fake Salesforce


class FakeSF:
    def __init__(self, n=3):
        self.n = n
        self.queries = []
        self.created = []
        self.members = []
        self.Contact = SimpleNamespace(describe=lambda: {"fields": [
            {"name": "College__c", "label": "College", "type": "picklist",
             "picklistValues": [{"value": "ILR", "active": True}, {"value": "Old", "active": False}]},
            {"name": "Birthdate", "label": "Birthdate", "type": "date", "picklistValues": []},
            {"name": "MailingStateCode", "label": "Mailing State Code", "type": "picklist",
             "picklistValues": [{"value": "NY", "active": True}, {"value": "ON", "active": True}]},
        ]})
        self.Marketing_List__c = SimpleNamespace(create=self._create)
        self.bulk = SimpleNamespace(Marketing_List_Member__c=SimpleNamespace(insert=self._insert))

    def _create(self, rec):
        self.created.append(rec)
        return {"id": "a01LIST"}

    def _insert(self, rows, batch_size):
        self.members.extend(rows)
        return [{"success": True}] * len(rows)

    def query(self, soql):
        self.queries.append(soql)
        if "COUNT()" in soql:
            return {"totalSize": self.n, "records": []}
        return {"totalSize": self.n, "records": [{"attributes": {}, "FirstName": "Ava"}]}

    def query_all(self, soql):
        self.queries.append(soql)
        return {"records": [{"Id": f"003{i}"} for i in range(self.n)]}


def test_schema_hides_disallowed_fields_and_inactive_values():
    schema = ToolRunner(FakeSF(), confirm=None).run("get_schema", {})
    assert [f["name"] for f in schema["fields"]] == ["College__c", "MailingStateCode"]
    assert schema["fields"][0]["values"] == ["ILR"]
    assert "values" not in schema["fields"][1] and "NY" in schema["fields"][1]["note"]


def test_preview_returns_count_and_sample():
    sf = FakeSF(n=7)
    r = ToolRunner(sf, confirm=None).run("preview_audience", {"where_clause": "College__c = 'ILR'"})
    assert r["count"] == 7 and r["sample"] == [{"FirstName": "Ava"}]
    assert all("HasOptedOutOfEmail = false" in q for q in sf.queries)


def test_guardrail_error_goes_back_to_model_not_salesforce():
    sf = FakeSF()
    r = ToolRunner(sf, confirm=None).run("preview_audience", {"where_clause": "Birthdate = TODAY"})
    assert r["error"].startswith("Blocked by guardrail") and sf.queries == []


def test_create_needs_a_person_to_say_yes():
    sf = FakeSF()
    r = ToolRunner(sf, confirm=lambda prompt: False).run(
        "create_marketing_list", {"name": "x", "description": "x", "where_clause": "College__c = 'ILR'"})
    assert "declined" in r["error"] and sf.created == []


def test_create_disabled_in_eval_mode():
    sf = FakeSF()
    r = ToolRunner(sf, confirm=None).run(
        "create_marketing_list", {"name": "x", "description": "x", "where_clause": "College__c = 'ILR'"})
    assert "turned off" in r["error"] and sf.created == []


def test_create_after_approval():
    sf = FakeSF(n=3)
    r = ToolRunner(sf, confirm=lambda prompt: True).run(
        "create_marketing_list", {"name": "ILR list", "description": "ILR", "where_clause": "College__c = 'ILR'"})
    assert r == {"list_id": "a01LIST", "name": "ILR list", "members_added": 3, "members_failed": 0}
    assert sf.created[0]["Source_Filter__c"] == "College__c = 'ILR'"
    assert sf.members[0] == {"Marketing_List__c": "a01LIST", "Contact__c": "0030"}


def test_deferred_create_waits_for_button():
    sf = FakeSF(n=3)
    runner = ToolRunner(sf, confirm=DEFERRED)
    r = runner.run("create_marketing_list",
                   {"name": "ILR list", "description": "ILR", "where_clause": "College__c = 'ILR'"})
    assert r["status"] == "awaiting_approval" and r["count"] == 3
    assert sf.created == []  # nothing written until the button is clicked
    done = runner.approve_pending()
    assert done["members_added"] == 3 and runner.pending is None
    assert runner.approve_pending()["error"].startswith("There is nothing")


def test_create_refuses_oversized_list():
    r = ToolRunner(FakeSF(n=9999), confirm=lambda p: True).run(
        "create_marketing_list", {"name": "x", "description": "x", "where_clause": "College__c = 'ILR'"})
    assert "limit" in r["error"]


# agent loop, with a scripted fake model


def block(**kw):
    return SimpleNamespace(**kw)


class ScriptedModel:
    """Plays back canned model responses, recording what it was sent."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        return self.responses.pop(0)


def test_agent_recovers_from_guardrail_error():
    model = ScriptedModel([
        block(stop_reason="tool_use", content=[
            block(type="tool_use", id="t1", name="preview_audience", input={"where_clause": "Birthdate = TODAY"})]),
        block(stop_reason="tool_use", content=[
            block(type="tool_use", id="t2", name="preview_audience", input={"where_clause": "College__c = 'ILR'"})]),
        block(stop_reason="end_turn", content=[block(type="text", text="3 ILR contacts match.")]),
    ])
    runner = ToolRunner(FakeSF(), confirm=None)
    reply = ListBuilderAgent(runner, client=model).send("ILR folks")
    assert reply == "3 ILR contacts match."
    first_result = model.calls[1]["messages"][2]["content"][0]  # user, assistant, tool result
    assert first_result["is_error"] is True and "guardrail" in first_result["content"]
    assert [c["tool"] for c in runner.log] == ["preview_audience", "preview_audience"]
