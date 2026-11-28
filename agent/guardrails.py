"""Guardrails for model-written SOQL filters.

Design choice: the model never writes a full SOQL query. It only writes a
WHERE-clause filter. Our code builds the rest of the query, so the model can't
choose which object to read, which fields come back, or skip the email
opt-out rule. This module checks that filter before it reaches Salesforce.
"""

import re

# Fields the agent may filter on. Everything else on Contact (Birthdate,
# phone numbers, any student-record fields) is invisible to it.
ALLOWED_FIELDS = {
    "FirstName",
    "LastName",
    "Email",
    "MailingStateCode",    # two-letter code, such as NY (State and Country picklists)
    "MailingCountryCode",  # two-letter code, such as US
    "College__c",
    "Student_Level__c",
    "Class_Year__c",
    "Events_Attended__c",
}

# SOQL words a filter is allowed to use.
ALLOWED_KEYWORDS = {
    "AND", "OR", "NOT", "IN", "LIKE", "INCLUDES", "EXCLUDES",
    "NULL", "TRUE", "FALSE",
    # Relative date literals, in case date fields are added later.
    "TODAY", "YESTERDAY", "THIS_YEAR", "LAST_YEAR", "NEXT_YEAR",
    "THIS_MONTH", "LAST_MONTH", "LAST_N_DAYS", "NEXT_N_DAYS",
}

# Words that must never appear, even inside an otherwise valid filter.
FORBIDDEN_KEYWORDS = {
    "SELECT", "FROM", "LIMIT", "OFFSET", "ORDER", "GROUP", "HAVING",
    "UPDATE", "DELETE", "INSERT", "UPSERT", "MERGE", "UNDELETE",
    "TYPEOF", "WITH", "FOR", "USING", "SCOPE", "ALL", "ROWS",
}

MAX_FILTER_LENGTH = 1000

_STRING_LITERAL = re.compile(r"'(?:\\.|[^'\\])*'")
_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_.]*")


class GuardrailError(ValueError):
    """Raised when a filter breaks a rule. The message goes back to the model
    so it can correct itself."""


def validate_where_clause(where: str) -> str:
    """Return the cleaned filter, or raise GuardrailError explaining why not."""
    if not where or not where.strip():
        raise GuardrailError("The filter is empty. Describe who should be on the list.")
    where = where.strip()
    if len(where) > MAX_FILTER_LENGTH:
        raise GuardrailError(f"The filter is longer than {MAX_FILTER_LENGTH} characters.")
    if where.upper().startswith("WHERE "):
        where = where[6:].strip()

    # Take out quoted values first so a value like 'Select Committee'
    # isn't mistaken for a keyword.
    without_strings = _STRING_LITERAL.sub("''", where)
    if "'" in without_strings.replace("''", ""):
        raise GuardrailError("The filter has an unmatched quote.")
    if ";" in without_strings or "--" in without_strings or "/*" in without_strings:
        raise GuardrailError("Semicolons and comments are not allowed in a filter.")
    if without_strings.count("(") != without_strings.count(")"):
        raise GuardrailError("The filter's parentheses don't balance.")

    tokens = _IDENTIFIER.findall(without_strings)
    # Check for forbidden keywords first: that message tells the model more.
    for token in tokens:
        if token.upper() in FORBIDDEN_KEYWORDS:
            raise GuardrailError(
                f"'{token}' is not allowed. Write only the conditions of a WHERE "
                "clause, with no subqueries, sorting or limits."
            )
    for token in tokens:
        if token.upper() in ALLOWED_KEYWORDS:
            continue
        if "." in token:
            raise GuardrailError(
                f"'{token}' looks like a relationship field. Only these fields "
                f"can be used: {sorted(ALLOWED_FIELDS)}"
            )
        if token not in ALLOWED_FIELDS:
            raise GuardrailError(
                f"'{token}' is not a field you can filter on. Allowed fields: "
                f"{sorted(ALLOWED_FIELDS)}"
            )
    return where


def build_query(where: str, select: str = "Id", limit: int | None = None) -> str:
    """Build the full query around a validated filter.

    Opted-out contacts are always removed here, in code, so neither the model
    nor the person typing the request can turn that off.
    """
    where = validate_where_clause(where)
    soql = f"SELECT {select} FROM Contact WHERE ({where}) AND HasOptedOutOfEmail = false"
    if limit:
        soql += f" LIMIT {int(limit)}"
    return soql
