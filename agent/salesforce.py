"""Connect to your Developer Edition org.

By default this borrows the login you already made with the Salesforce CLI
(sf org login web --alias listbuilder), so no password is stored anywhere.
"""

import json
import os
import subprocess

from simple_salesforce import Salesforce


def connect() -> Salesforce:
    org = os.environ.get("SF_TARGET_ORG", "listbuilder")
    try:
        out = subprocess.run(
            ["sf", "org", "display", "--target-org", org, "--json"],
            capture_output=True, text=True, check=True,
        ).stdout
    except FileNotFoundError:
        raise SystemExit("The Salesforce CLI (sf) isn't installed or isn't on your PATH.")
    except subprocess.CalledProcessError as e:
        raise SystemExit(
            f"Couldn't get a session for org '{org}'. Run:\n"
            f"  sf org login web --alias {org}\n\n{e.stdout or e.stderr}"
        )
    info = json.loads(out)["result"]
    return Salesforce(instance_url=info["instanceUrl"], session_id=info["accessToken"])


def load_env(path: str = ".env") -> None:
    """Read KEY=value lines from .env into the environment (no extra library needed)."""
    if not os.path.exists(path):
        return
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip('"'))
