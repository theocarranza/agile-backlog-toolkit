#!/usr/bin/env bash
# The single full-stack installer: use locally or bootstrap a pinned source ref.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" && pwd)"
repo="${PLUGIN_INSTALL_REPO:-theocarranza/agile-backlog-toolkit}"
ref="${PLUGIN_INSTALL_REF:-main}"
args=()
while (($#)); do
  case "$1" in
    --repo) repo="${2:?--repo requires a value}"; shift 2 ;;
    --ref) ref="${2:?--ref requires a value}"; shift 2 ;;
    *) args+=("$1"); shift ;;
  esac
done
if [[ -f "$root/scripts/install.py" && -f "$root/.plugin/plugin.json" ]]; then
  exec python3 -u "$root/scripts/install.py" "${args[@]}"
fi
if [[ " ${args[*]} " == *" --from-source "* ]]; then
  echo "error: --from-source requires a persistent local checkout." >&2
  exit 2
fi
case "$repo" in
  https://*|git@*|ssh://*|file://*|/*|./*|../*) url="$repo" ;;
  */*) url="https://github.com/$repo.git" ;;
  *) echo "error: invalid --repo; use owner/repository or Git URL." >&2; exit 2 ;;
esac
stage="$(mktemp -d "${TMPDIR:-/tmp}/agile-installer.XXXXXX")"
trap 'rm -rf -- "$stage"' EXIT
echo "[*] Fetching installer source $repo@$ref"
git clone --quiet --depth 1 --branch "$ref" "$url" "$stage/source"
# Read prompts from the terminal even when this bootstrap itself was piped into bash.
if [[ -t 0 ]] || [[ " ${args[*]} " == *" -y "* || " ${args[*]} " == *" --yes "* ]]; then
  python3 -u "$stage/source/scripts/install.py" "${args[@]}"
elif [[ -r /dev/tty ]]; then
  python3 -u "$stage/source/scripts/install.py" "${args[@]}" </dev/tty
else
  echo "error: use --yes when installing without an interactive terminal." >&2
  exit 2
fi
