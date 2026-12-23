#!/usr/bin/env bash
# Merge the versioned Claude Code settings into ~/.claude/settings.json, keeping the rest
#
# The fragments, in order: bootstrap/claude/settings.json (public: the agent tooling's hooks, the
# preferences), then settings.json.private beside it when present (dotfiles-private's, linked by
# dotfiles-private-link on work hosts: plugins, marketplaces, permission rules, the status line).
# A fragment's values win, objects merge key by key, lists (permission rules) gain the entries
# they lack. Hooks: ours, a handler running a program the fragment's hooks run (agent-state,
# agent-notify..., or its retired claude-* name), give way to the fragment's; other tools' hooks stay.
#
# Nothing to change: nothing written; else the old file is kept as settings.json.bak-<date>.
# boot.sh reruns this only when this script changes: after editing a fragment, run it by hand
# (bash bootstrap/boot.d/common/15_claude_settings.sh [--dry-run]).
# Tests: bootstrap/claude/settings-test.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FRAGMENT_DIR="$(cd "$SCRIPT_DIR/../../claude" && pwd)"
SETTINGS="$HOME/.claude/settings.json"

dry_run=0

# extract parameters
while test $# -gt 0
do
	case "$1" in
		--dry-run) dry_run=1
			;;
	esac
	shift
done

MERGE='
def deep($a; $b):
  if ($a | type) == "object" and ($b | type) == "object" then
    reduce ($b | keys_unsorted[]) as $k ($a; .[$k] = deep($a[$k]; $b[$k]))
  elif ($a | type) == "array" and ($b | type) == "array" then $a + ($b - $a)
  else $b end;

def program: .command | gsub("[\"\\x27]"; "") | split(" ")
  | map(select(. != "" and . != "bash" and . != "sh")) | (.[0] // "") | split("/") | last;

# ours: the programs the fragment runs, and the retired claude-* names of the agent-* tools
def hooks($frag):
  ([$frag[][].hooks[] | program] | unique) as $programs
  | ($programs + [$programs[] | select(startswith("agent-")) | "claude-" + ltrimstr("agent-")]) as $ours
  | map_values(map(.hooks |= map(select(program | IN($ours[]) | not)) | select(.hooks != [])))
  | reduce ($frag | to_entries[]) as $e (.; .[$e.key] = (.[$e.key] // []) + $e.value)
  | with_entries(select(.value != []));

$f[0] as $frag
| deep(.; $frag | del(.hooks))
| if $frag.hooks then .hooks = ((.hooks // {}) | hooks($frag.hooks)) else . end
'

command -v jq > /dev/null || { echo "claude settings: jq not found, nothing merged" >&2; exit 1; }

fragments=("$FRAGMENT_DIR/settings.json")
[ ! -e "$FRAGMENT_DIR/settings.json.private" ] || fragments+=("$FRAGMENT_DIR/settings.json.private")

current='{}'
if [ -e "$SETTINGS" ]; then
	current=$(jq . "$SETTINGS") || { echo "claude settings: $SETTINGS isn't JSON, nothing merged" >&2; exit 1; }
fi

merged=$current
for fragment in "${fragments[@]}"; do
	merged=$(jq --slurpfile f "$fragment" "$MERGE" <<< "$merged")
done

if [ "$(jq -n --argjson a "$current" --argjson b "$merged" '$a == $b')" = true ]; then
	echo "claude settings: $SETTINGS up to date"
	exit 0
fi

if [[ ${dry_run} == 1 ]]; then
	echo "(DRY RUN) claude settings: what merging ${fragments[*]##*/} would change in $SETTINGS:"
	diff -u <(jq -S . <<< "$current") <(jq -S . <<< "$merged") || true
	exit 0
fi

# The old file kept, the new one moved in whole
mkdir -p "$(dirname "$SETTINGS")"
backup=""
if [ -e "$SETTINGS" ]; then
	backup="$SETTINGS.bak-$(date +%Y%m%d-%H%M%S)"
	cp -p "$SETTINGS" "$backup"
fi
printf '%s\n' "$merged" > "$SETTINGS.tmp.$$"
mv "$SETTINGS.tmp.$$" "$SETTINGS"

echo "claude settings: merged ${fragments[*]##*/} into $SETTINGS${backup:+ (the old one: $backup)}"
