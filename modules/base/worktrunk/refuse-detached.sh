#!/bin/sh
# Worktrunk pre-remove hook, runs in the worktree. Worktrunk keeps an unmerged branch, but removes a
# detached worktree without looking at its commits; stop when no branch or tag has them.
git symbolic-ref -q HEAD >/dev/null && exit 0
refs=$(git for-each-ref --contains HEAD --count=1) || exit 1
[ -n "$refs" ] && exit 0
echo "detached HEAD with commits on no branch; save them first: git -C $PWD switch -c <branch>" >&2
exit 1
