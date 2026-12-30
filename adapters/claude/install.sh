#!/usr/bin/env bash
# Compatibility pointer. Installation is owned exclusively by the root full-stack installer.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/../.." && pwd)"
if [[ -f "$root/scripts/install.py" ]]; then
  exec bash "$root/install.sh" --target "claude" "$@"
fi
echo "This installer moved to https://github.com/theocarranza/agile-backlog-toolkit/blob/main/install.sh" >&2
exit 2
