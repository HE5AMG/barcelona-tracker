#!/usr/bin/env python3
"""Decide whether a scheduled run should refresh the tracker data.

The refresh cadence follows Barcelona's next match instead of a fixed
interval: if the next match is days away, scheduled runs do nothing until
one hour before kickoff. After that pre-match refresh, the next refresh is
two hours after kickoff, to pick up the result. The cycle then repeats
from the following match. Push and manual runs always refresh.
"""

import json
import os
import sys
from datetime import datetime, timedelta, timezone

PRE_MATCH = timedelta(hours=1)
POST_MATCH = timedelta(hours=2)
RETRY_AFTER = timedelta(hours=1)
NO_MATCH_REFRESH = timedelta(days=7)


def parse(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def decide(data, now, event):
    if event != "schedule":
        return True, f"event is {event or 'unknown'}, always refresh"

    as_of = parse(data["asOf"])
    next_match = data.get("nextMatch")
    if not next_match:
        due = now - as_of >= NO_MATCH_REFRESH
        return due, "no next match scheduled; refresh weekly"

    kickoff = parse(next_match["kickoffUtc"])
    if as_of < kickoff - PRE_MATCH:
        due_at = kickoff - PRE_MATCH
        return now >= due_at, f"next refresh one hour before kickoff ({due_at.isoformat()})"
    if as_of < kickoff + POST_MATCH:
        due_at = kickoff + POST_MATCH
        return now >= due_at, f"next refresh two hours after kickoff ({due_at.isoformat()})"
    # The match should be finished but is still listed as next (for
    # example it was postponed or ESPN has not finalised it yet).
    due = now - as_of >= RETRY_AFTER
    return due, "match time passed but still listed as next; retry hourly"


def main():
    event = os.environ.get("GITHUB_EVENT_NAME", "")
    now_env = os.environ.get("GATE_NOW_ISO")
    now = parse(now_env) if now_env else datetime.now(timezone.utc)
    with open("data.json", encoding="utf-8") as fh:
        data = json.load(fh)
    due, reason = decide(data, now, event)
    print(f"due={str(due).lower()} ({reason})")
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as fh:
            fh.write(f"due={str(due).lower()}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
