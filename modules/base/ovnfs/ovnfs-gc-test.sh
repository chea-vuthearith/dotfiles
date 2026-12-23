#!/usr/bin/env bash
# Checks ovnfs-gc against a throwaway daemon and repository: each case names the checkout after what must
# happen to it (gone-*, keep-*). Needs fusermount3; run it after bumping ovnfs or changing ovnfs-gc.py:
#   ovnfs-gc-test.sh <ovnfs binary> <ovnfs-gc command>
set -euo pipefail

bin=$(realpath "$1")
gc=$(realpath "$2")
work=$(mktemp -d "$HOME/.cache/ovnfs-gc-test.XXXXXX")
mkdir "$work/bin"
ln -s "$bin" "$work/bin/ovnfs"
export PATH=$work/bin:$PATH OVNFS_STATE=$work/state OVNFS_MOUNT=$work/mnt OVNFS_IDLE_EXIT=0
export OVNFS_MEMORY=0 OVNFS_STALE_PURGE=0 OVNFS_GIT_REMOTES=0
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
sleeper=""
cleanup() {
  [[ -z $sleeper ]] || kill "$sleeper" 2>/dev/null || true
  ovnfs stop >/dev/null 2>&1 || ovnfs stop >/dev/null 2>&1 || true
  rm -rf "$work"
}
trap cleanup EXIT

src=$work/src
git init -qb main "$src"
cd "$src"
printf 'a\nb\n' >f.txt
echo 1 >g.txt
printf 'notes/\nnode_modules/\ndist/\n.env\n' >.gitignore
mkdir notes node_modules
echo E=1 >.env
echo dep >node_modules/dep
git add .
git commit -qm old
echo 2 >g.txt
git commit -qam init

ovnfs start >/dev/null
co() {
  cd "$src"
  ovnfs new --name "$1" >/dev/null 2>&1
  cd "$work/mnt/$1"
}

co gone-untouched
co gone-build-output; echo x >node_modules/dep2; mkdir dist; echo x >dist/out
co gone-reverted; echo x >f.txt; git checkout -q f.txt
co gone-applied; echo new >applied.txt; ovnfs apply gone-applied >/dev/null
co gone-landed; echo l >landed.txt; git add .; git commit -qm landed; ovnfs land gone-landed >/dev/null
co gone-committed; echo c1 >later.txt; ovnfs apply gone-committed >/dev/null
(cd "$src" && git add later.txt && git commit -qm later && echo c2 >later.txt && git commit -qam later2)

co gone-applied-twice; echo 1 >twice.txt; mkdir sub; echo x >sub/x; ovnfs apply gone-applied-twice >/dev/null; echo 2 >twice.txt; rm -r sub; ovnfs apply gone-applied-twice >/dev/null

co keep-edit; echo x >f.txt
co keep-new-file; echo x >"new file.txt"
co keep-delete; rm f.txt
co keep-chmod; chmod +x f.txt
co keep-old-version; echo 1 >g.txt
co keep-commit; echo x >f.txt; git commit -qam work; git checkout -q HEAD~1
co keep-branch; git switch -qc side; echo x >f.txt; git commit -qam side; git switch -q main
co keep-stash; echo x >f.txt; git stash -q
co keep-staged; echo x >f.txt; git add f.txt; printf 'a\nb\n' >f.txt
co keep-secret; echo E=2 >.env
co keep-ignored-notes; echo plan >notes/plan
co keep-snapshot; echo x >f.txt; ovnfs snap keep-snapshot >/dev/null; git checkout -q f.txt
# applied, then thrown away in the folder: ovnfs still marks it stale
co keep-apply-undone; echo x >undone.txt; ovnfs apply keep-apply-undone >/dev/null; rm "$src/undone.txt"
co keep-edited-after-apply; echo x >after.txt; ovnfs apply keep-edited-after-apply >/dev/null; echo y >after.txt
co keep-secret-applied; echo E=3 >.env; echo x >env.txt; ovnfs apply keep-secret-applied >/dev/null
co keep-chmod-applied; chmod +x g.txt; ovnfs apply keep-chmod-applied >/dev/null; chmod -x "$src/g.txt"
co keep-replaced-dir; rm -r notes; mkdir notes; echo x >notes/new
co keep-busy
sleep 300 &
sleeper=$!
cd "$work"

sleep 3 # applied files move to the store in the background

all=$(ovnfs --json ls | jq -r '.checkouts[].name' | sort)
! "$gc" | grep "would remove" || { echo "FAIL: a checkout in use today is not kept"; exit 1; }
"$gc" --idle 0 >"$work/dry"
[[ $(ovnfs --json ls | jq -r '.checkouts[].name' | sort) == "$all" ]] || { echo "FAIL: a dry run removed something"; exit 1; }
"$gc" --idle 0 --apply | sed "s|$work/||g"
left=$(ovnfs --json ls | jq -r '.checkouts[].name' | sort)
if [[ $left != "$(grep ^keep- <<<"$all")" ]]; then
  echo "FAIL: left is not exactly keep-*:"
  diff <(grep ^keep- <<<"$all") <(echo "$left")
  exit 1
fi
echo "ok: $(grep -c ^gone- <<<"$all") removed, $(wc -l <<<"$left") kept"
