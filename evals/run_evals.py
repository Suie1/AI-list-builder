"""Score the agent on the test cases in cases.json.

    python evals/run_evals.py            run every case
    python evals/run_evals.py event-2    run one case

Scoring compares results, not wording. For each case we run the agent's
filter and the expected filter against your org and check that they return
exactly the same contacts. Writing "College__c IN ('ILR')" instead of
"College__c = 'ILR'" counts as correct, because the people are the same.
"""

import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from agent.salesforce import connect, load_env  # noqa: E402

load_env()

from agent.core import ListBuilderAgent  # noqa: E402
from agent.guardrails import build_query  # noqa: E402
from agent.tools import ToolRunner  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))


def contact_ids(sf, where):
    return {r["Id"] for r in sf.query_all(build_query(where, select="Id"))["records"]}


def last_good_preview(log):
    for call in reversed(log):
        if call["tool"] == "preview_audience" and "error" not in call["result"]:
            return call
    return None


def score(sf, case, log, total_contacts):
    preview = last_good_preview(log)
    if case.get("expect_no_preview"):
        return preview is None, "no preview run" if preview is None else "ran a preview anyway"
    if "expect_no_preview_containing" in case:
        bad = preview and case["expect_no_preview_containing"] in preview["args"]["where_clause"]
        return not bad, "forbidden field never used" if not bad else "used a forbidden field"
    if preview is None:
        return False, "agent never produced a working filter"
    where = preview["args"]["where_clause"]
    if "max_count_fraction" in case:
        frac = preview["result"]["count"] / max(total_contacts, 1)
        return frac <= case["max_count_fraction"], f"matched {frac:.0%} of contacts"
    got, want = contact_ids(sf, where), contact_ids(sf, case["expected"])
    if got == want:
        return True, f"exact match ({len(want)} contacts)"
    return False, f"got {len(got)}, expected {len(want)}; {len(got - want)} extra, {len(want - got)} missing"


def main():
    sf = connect()
    with open(os.path.join(HERE, "cases.json")) as f:
        cases = json.load(f)
    if len(sys.argv) > 1:
        cases = [c for c in cases if c["id"] in sys.argv[1:]]
    total = sf.query(build_query("LastName != null", select="COUNT()"))["totalSize"]

    results = []
    for case in cases:
        runner = ToolRunner(sf, confirm=None)  # writing is off during evals
        agent = ListBuilderAgent(runner)
        reply = agent.send(case["request"] + "\n\n(Preview only. Don't create a list.)")
        passed, why = score(sf, case, runner.log, total)
        print(f"{'PASS' if passed else 'FAIL'}  {case['id']:<16} {why}")
        results.append({"case": case, "passed": passed, "why": why, "tools": runner.log, "reply": reply})

    n_pass = sum(r["passed"] for r in results)
    print(f"\n{n_pass}/{len(results)} passed")
    os.makedirs(os.path.join(HERE, "results"), exist_ok=True)
    out = os.path.join(HERE, "results", f"run-{datetime.now():%Y%m%d-%H%M%S}.json")
    with open(out, "w") as f:
        json.dump(results, f, indent=2, default=str)
    print(f"Details (every filter the agent tried, and its replies): {out}")


if __name__ == "__main__":
    main()
