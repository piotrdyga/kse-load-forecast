"""Create or update the alerting policies from cloud/alerts/*.json in Cloud Monitoring.

Run from the repo root, after "gcloud auth application-default login":
    python cloud/setup_alerts.py            # attach every verified SMS and e-mail channel
    python cloud/setup_alerts.py --dry-run  # only show what would be done

Notification channels (the phone number, the e-mail address) are created and verified by hand in
the Google Cloud console (docs/monitoring.md, section 5), never in this repository. The script
finds them in the project by type; to choose them explicitly instead, set KSE_ALERT_CHANNELS to a
comma-separated list of channel resource names (projects/.../notificationChannels/...). It
prints only channel types and display names, never the number or address. Safe to run again:
a policy with the same label kse_policy (= the file name) is replaced in place (PATCH).

The SMS has two parts (checked 2026-12-28): the documentation subject (our plain-language text,
with numbers in the weekly review), then a line added by Google, "[Google] ALRT-<severity>
<policy name> <condition name>". So the subjects carry the message and the names stay short,
in Polish without Polish letters (they make an SMS hold half as much text).
"""

import argparse
import json
import os
import sys
from pathlib import Path

import google.auth
from google.auth.transport.requests import AuthorizedSession

PROJECT = os.environ.get("KSE_GCP_PROJECT", "kse-load-forecast")
API = f"https://monitoring.googleapis.com/v3/projects/{PROJECT}"
ALERTS_DIR = Path(__file__).parent / "alerts"
CHANNEL_TYPES = {"sms", "email"}
# English names of the first version (before the kse_policy label), to update them in place.
OLD_NAMES = {
    "KSE: daily forecast failed": "pipeline_failed",
    "KSE: no successful forecast run in 25 h": "no_successful_run",
    "KSE: model status changed to alert": "model_status_alert",
    "KSE: AI assistant failing": "assistant_error",
    "KSE: weekly model summary (reminder)": "weekly_summary",
}


def session() -> AuthorizedSession:
    try:  # system certificate store (an antivirus may replace HTTPS certificates); verification stays on
        import truststore

        truststore.inject_into_ssl()
    except ImportError:
        pass
    credentials, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/monitoring"])
    s = AuthorizedSession(credentials)
    s.headers["x-goog-user-project"] = PROJECT  # user credentials need a quota project
    return s


def list_all(s: AuthorizedSession, url: str, key: str) -> list[dict]:
    items, token = [], None
    while True:
        r = s.get(url, params={"pageToken": token} if token else None)
        r.raise_for_status()
        body = r.json()
        items += body.get(key, [])
        token = body.get("nextPageToken")
        if not token:
            return items


def channels(s: AuthorizedSession) -> list[str]:
    explicit = os.environ.get("KSE_ALERT_CHANNELS")
    if explicit:
        return [c.strip() for c in explicit.split(",") if c.strip()]
    found = []
    for ch in list_all(s, f"{API}/notificationChannels", "notificationChannels"):
        verified = ch.get("verificationStatus") in (None, "VERIFIED")  # e-mail has no verification
        if ch.get("type") in CHANNEL_TYPES and ch.get("enabled", True) and verified:
            found.append(ch["name"])
            print(f"  channel: {ch['type']}: {ch.get('displayName', '')}")
        elif ch.get("type") in CHANNEL_TYPES:
            print(f"  skipped (not verified or disabled): {ch['type']}: {ch.get('displayName', '')}")
    return found


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    s = session()
    chans = channels(s)
    if not chans:
        print("No verified SMS/e-mail channel: policies are created without notifications.")
    existing = {}
    for p in list_all(s, f"{API}/alertPolicies", "alertPolicies"):
        key = p.get("userLabels", {}).get("kse_policy") or OLD_NAMES.get(p["displayName"])
        if key:
            existing[key] = p["name"]

    for path in sorted(ALERTS_DIR.glob("*.json")):
        policy = json.loads(path.read_text(encoding="utf-8"))
        policy["notificationChannels"] = chans
        name = existing.get(path.stem)
        action = "update" if name else "create"
        print(f"{action}: {policy['displayName']} ({len(chans)} channels)")
        if args.dry_run:
            continue
        if name:
            r = s.patch(f"https://monitoring.googleapis.com/v3/{name}", json=policy)
        else:
            r = s.post(f"{API}/alertPolicies", json=policy)
        if not r.ok:
            sys.exit(f"{path.name}: {r.status_code} {r.text}")


if __name__ == "__main__":
    main()
