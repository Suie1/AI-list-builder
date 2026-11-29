"""The tools the agent can call, and the code that runs each one.

There are three tools:
  get_schema            read-only: which fields and values exist
  preview_audience      read-only: how many people match a filter, plus a sample
  create_marketing_list writes to Salesforce, but only after a person says yes

The model asks for a tool; this file decides whether that's allowed and does the work.
"""

from typing import Callable

from .guardrails import ALLOWED_FIELDS, GuardrailError, build_query, validate_where_clause

MAX_LIST_SIZE = 5000
SAMPLE_SIZE = 5
DEFERRED = "deferred"  # approval comes later, from a button in the web UI

CODE_FIELDS = {
    "MailingStateCode": "Two-letter state or province code, for example 'NY' or 'CA'.",
    "MailingCountryCode": "Two-letter ISO country code, for example 'US' or 'CA'.",
}

TOOL_DEFINITIONS = [
    {
        "name": "get_schema",
        "description": (
            "Returns the Contact fields you may filter on, with each field's type "
            "and, for picklists, the exact allowed values. Call this before writing "
            "a filter so you use real field names and values."
        ),
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "preview_audience",
        "description": (
            "Counts the contacts who match a filter and returns a small sample. "
            "Read-only. Pass only the conditions of a SOQL WHERE clause on Contact, "
            "for example: Student_Level__c = 'Undergraduate' AND College__c = 'Engineering'. "
            "Multi-select picklists use INCLUDES, for example: "
            "Events_Attended__c INCLUDES ('Fall Open House'). "
            "Contacts who opted out of email are always left out automatically."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "where_clause": {
                    "type": "string",
                    "description": "Conditions only: no SELECT, FROM, LIMIT or semicolons.",
                }
            },
            "required": ["where_clause"],
        },
    },
    {
        "name": "create_marketing_list",
        "description": (
            "Creates a Marketing_List__c record and adds every matching contact as a "
            "Marketing_List_Member__c. A person must approve this before it runs. "
            "Only call it after preview_audience has shown a count the user has seen."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Short list name, max 80 characters."},
                "description": {"type": "string", "description": "Plain-English description of the audience."},
                "where_clause": {"type": "string", "description": "The same filter used in the preview."},
            },
            "required": ["name", "description", "where_clause"],
        },
    },
]


class ToolRunner:
    """Runs tool calls against Salesforce.

    sf:      a simple_salesforce.Salesforce connection (or a test double)
    confirm: a function that asks a person yes/no and returns True or False;
             DEFERRED, so a web page can approve later with approve_pending();
             or None, which turns writing off (used by the evals).
    """

    def __init__(self, sf, confirm: Callable[[str], bool] | str | None):
        self.sf = sf
        self.confirm = confirm
        self.pending: dict | None = None  # a list waiting for the web UI's button
        self.log: list[dict] = []  # every call, for evals and your write-up
        self._schema_cache = None

    def run(self, name: str, args: dict) -> dict:
        try:
            if name == "get_schema":
                result = self.get_schema()
            elif name == "preview_audience":
                result = self.preview_audience(args.get("where_clause", ""))
            elif name == "create_marketing_list":
                result = self.create_marketing_list(
                    args.get("name", ""), args.get("description", ""), args.get("where_clause", "")
                )
            else:
                result = {"error": f"Unknown tool {name}"}
        except GuardrailError as e:
            result = {"error": f"Blocked by guardrail: {e}"}
        except Exception as e:  # a Salesforce error, such as a bad picklist value
            result = {"error": f"Salesforce error: {e}"}
        self.log.append({"tool": name, "args": args, "result": result})
        return result

    # read-only tools

    def get_schema(self) -> dict:
        if self._schema_cache is None:
            describe = self.sf.Contact.describe()
            fields = []
            for f in describe["fields"]:
                if f["name"] not in ALLOWED_FIELDS:
                    continue
                entry = {"name": f["name"], "label": f["label"], "type": f["type"]}
                if f["name"] in CODE_FIELDS:
                    # These picklists hold every state and country in the world.
                    # A hint is enough and keeps the prompt small.
                    entry["note"] = CODE_FIELDS[f["name"]]
                else:
                    values = [p["value"] for p in f.get("picklistValues", []) if p.get("active")]
                    if values:
                        entry["values"] = values
                fields.append(entry)
            self._schema_cache = {"object": "Contact", "fields": fields}
        return self._schema_cache

    def preview_audience(self, where: str) -> dict:
        count = self.sf.query(build_query(where, select="COUNT()"))["totalSize"]
        sample = self.sf.query(
            build_query(
                where,
                select="FirstName, LastName, College__c, Student_Level__c, Class_Year__c",
                limit=SAMPLE_SIZE,
            )
        )["records"]
        for r in sample:
            r.pop("attributes", None)
        return {"count": count, "sample": sample}

    # write tool

    def create_marketing_list(self, name: str, description: str, where: str) -> dict:
        where = validate_where_clause(where)
        if self.confirm is None:
            return {"error": "Creating lists is turned off in this mode."}
        name = name.strip()[:80] or "Untitled list"
        count = self._checked_count(where)

        # The model can ask to write, but only a person can approve it.
        if self.confirm == DEFERRED:
            # Web UI: park the request and let a button approve it later.
            self.pending = {"name": name, "description": description, "where_clause": where, "count": count}
            return {
                "status": "awaiting_approval",
                "count": count,
                "message": "Nothing is created yet. Ask the user to review it and click Create list.",
            }
        prompt = (
            f"\nCreate list '{name}' with {count} contacts?\n"
            f"  Filter: {where}\n"
            f"  (Opted-out contacts are excluded.)"
        )
        if not self.confirm(prompt):
            return {"error": "The user declined. Nothing was created."}
        return self._create(name, description, where)

    def approve_pending(self) -> dict:
        """Called by the web UI's Create list button, never by the model."""
        p, self.pending = self.pending, None
        if p is None:
            return {"error": "There is nothing waiting for approval."}
        try:
            self._checked_count(p["where_clause"])  # data may have changed since the preview
            return self._create(p["name"], p["description"], p["where_clause"])
        except Exception as e:
            return {"error": str(e)}

    def _checked_count(self, where: str) -> int:
        count = self.sf.query(build_query(where, select="COUNT()"))["totalSize"]
        if count == 0:
            raise GuardrailError("No contacts match, so no list was created.")
        if count > MAX_LIST_SIZE:
            raise GuardrailError(f"{count} contacts match. The limit is {MAX_LIST_SIZE}; narrow the filter.")
        return count

    def _create(self, name: str, description: str, where: str) -> dict:
        ids = [r["Id"] for r in self.sf.query_all(build_query(where, select="Id"))["records"]]
        new_list = self.sf.Marketing_List__c.create(
            {"Name": name, "Description__c": description, "Source_Filter__c": where}
        )
        list_id = new_list["id"]
        members = [{"Marketing_List__c": list_id, "Contact__c": cid} for cid in ids]
        results = self.sf.bulk.Marketing_List_Member__c.insert(members, batch_size=2000)
        failed = [r for r in results if not r.get("success")]
        return {
            "list_id": list_id,
            "name": name,
            "members_added": len(ids) - len(failed),
            "members_failed": len(failed),
        }
