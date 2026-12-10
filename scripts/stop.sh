#!/usr/bin/env bash
# Stop native servers and the VM. Nothing is deleted.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib/env.sh"
"${LLMOPS_ROOT}/scripts/native.sh" down
colima stop --profile "${COLIMA_PROFILE}"
