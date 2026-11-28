"""Load 300 made-up contacts into your Developer Edition org.

    python scripts/seed_data.py          add contacts
    python scripts/seed_data.py --wipe   delete the seeded contacts first

All names and emails are fake (@example.edu). Never point this at a real org.
The random seed is fixed, so everyone running it gets the same data and the
eval answers stay correct.
"""

import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from agent.salesforce import connect, load_env  # noqa: E402

FIRST = ["Ava", "Ben", "Chloe", "Dev", "Elena", "Femi", "Grace", "Hiro", "Isla", "Jamal",
         "Kira", "Liam", "Maya", "Noah", "Omar", "Priya", "Quinn", "Rosa", "Sam", "Tara",
         "Uma", "Victor", "Wen", "Xavier", "Yara", "Zane"]
LAST = ["Abbott", "Barnes", "Chen", "Diaz", "Evans", "Fischer", "Garcia", "Haddad", "Ito",
        "Jensen", "Khan", "Lopez", "Murphy", "Nguyen", "Okafor", "Patel", "Quintero",
        "Rossi", "Singh", "Torres", "Ueda", "Vance", "Walsh", "Young", "Zhang"]
COLLEGES = ["Engineering", "Arts & Sciences", "CALS", "Hotel Administration", "ILR",
            "Human Ecology", "AAP"]
LEVELS = ["Undergraduate", "Graduate", "Alumni"]
EVENTS = ["Fall Open House", "Spring Career Fair", "Reunion Weekend", "Homecoming",
          "Info Session"]
STATES = ["NY", "NY", "NY", "PA", "NJ", "MA", "CA", "IL", "TX", "FL"]


def make_contacts(n=300):
    rng = random.Random(42)
    rows = []
    for i in range(n):
        level = rng.choices(LEVELS, weights=[5, 2, 3])[0]
        year = rng.randint(2027, 2030) if level != "Alumni" else rng.randint(1995, 2026)
        first, last = rng.choice(FIRST), rng.choice(LAST)
        rows.append({
            "FirstName": first,
            "LastName": last,
            "Email": f"{first.lower()}.{last.lower()}{i}@example.edu",
            # Code fields, because new orgs have State and Country picklists turned on.
            "MailingStateCode": rng.choice(STATES),
            "MailingCountryCode": "US",
            "College__c": rng.choice(COLLEGES),
            "Student_Level__c": level,
            "Class_Year__c": year,
            "Events_Attended__c": ";".join(rng.sample(EVENTS, k=rng.choice([0, 0, 1, 1, 2, 3]))) or None,
            "HasOptedOutOfEmail": rng.random() < 0.08,
        })
    return rows


def main():
    load_env()
    sf = connect()
    if "--wipe" in sys.argv:
        old = sf.query_all("SELECT Id FROM Contact WHERE Email LIKE '%@example.edu'")["records"]
        if old:
            sf.bulk.Contact.delete([{"Id": r["Id"]} for r in old])
        print(f"Deleted {len(old)} seeded contacts.")
    rows = make_contacts()
    results = sf.bulk.Contact.insert(rows, batch_size=200)
    ok = sum(1 for r in results if r.get("success"))
    print(f"Inserted {ok} of {len(rows)} contacts.")
    if ok < len(rows):
        print("First error:", next(r for r in results if not r.get("success")))


if __name__ == "__main__":
    main()
