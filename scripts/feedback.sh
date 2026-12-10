#!/usr/bin/env bash
# How users rated answers in the chat UI, per model (counts only, no text).
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib/env.sh"
require_cluster

kc -n llm-apps exec -i deploy/open-webui -c open-webui -- python - <<'PY'
import collections, json, sqlite3

rows = sqlite3.connect("/app/backend/data/webui.db").execute("select data from feedback")
votes = collections.Counter()
for (raw,) in rows:
    data = json.loads(raw)
    votes[data.get("model_id", "?"), "up" if data.get("rating", 0) > 0 else "down"] += 1
if not votes:
    print("no ratings yet: use the thumbs under an answer in the chat UI")
for (model, vote), count in sorted(votes.items()):
    print(f"{model:24} {vote:5} {count}")
PY
