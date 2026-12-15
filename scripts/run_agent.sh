#!/bin/sh
# Portable daily pipeline runner. Configure AGENT_CMD as a command string;
# it receives the repository's AGENTS.md path as its first positional argument.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"

python3 scripts/fetch_jobs.py

# The default is deliberately a no-op placeholder that demonstrates the
# instruction path argument. Set AGENT_CMD to your actual agent command.
AGENT_CMD=${AGENT_CMD:-'printf "Placeholder agent: configure AGENT_CMD; instructions: %s\\n"'}

today=$(date +%Y-%m-%d)
branch="applications/$today"
if git show-ref --verify --quiet "refs/heads/$branch"; then
    echo "Branch $branch already exists; refusing to reuse it. Remove it or run on another date." >&2
    exit 3
fi
git switch -c "$branch" 2>/dev/null || git checkout -b "$branch"

# Invoke through POSIX sh so AGENT_CMD may contain ordinary command arguments.
# The trailing argument supplies the universal repository instructions path.
sh -c "$AGENT_CMD \"\$1\"" sh "$ROOT/AGENTS.md"

# Stage pipeline outputs for review. This script never commits or pushes.
git add -A
echo "Staged changes on $branch. Review the diff before committing or pushing."
