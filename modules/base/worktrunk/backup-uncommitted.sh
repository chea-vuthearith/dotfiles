#!/bin/sh
# Worktrunk pre-remove hook, runs in the worktree. Only `wt remove --force` gets here with uncommitted
# work; commit it (untracked files included, ignored ones not) to the ref Worktrunk 0.82+ uses.
set -e
changes=$(git status --porcelain)
[ -n "$changes" ] || exit 0
branch=$(git branch --show-current)
ref=refs/wt-backup/${branch:-detached-$(git rev-parse --short HEAD)}
git add -A
tree=$(git write-tree)
commit=$(git commit-tree "$tree" -p HEAD -m "wt remove --force: $PWD")
git update-ref "$ref" "$commit"
echo "uncommitted work saved in $ref"
