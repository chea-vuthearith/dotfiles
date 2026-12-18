# pr-publish: check a PR body, upload its proof images, and publish it.
# Used by the omp tool pr_publish (./pr-publish.ts); see ./README.md.
# PR_PUBLISH_PATTERNS (set by the package) is the pr-description skill's banned.tsv.
usage() {
  cat <<'EOF'
usage: pr-publish --pr <n> --body-file <file> [--repo owner/name] [--title <t>]
                  [--image <path>\t<label>\t<caption>]... [--apply] [--confirm]
Without --apply: checks only, nothing is uploaded or edited.
Images are rendered as a table in place of the line "<!-- pr_publish:images -->".
EOF
}

pr='' repo='' body_file='' title='' apply='' confirm=''
images=()
while (($#)); do
  case $1 in
    --pr) pr=$2; shift 2 ;;
    --repo) repo=$2; shift 2 ;;
    --body-file) body_file=$2; shift 2 ;;
    --title) title=$2; shift 2 ;;
    --image) images+=("$2"); shift 2 ;;
    --apply) apply=1; shift ;;
    --confirm) confirm=1; shift ;;
    -h | --help) usage; exit 0 ;;
    *) usage >&2; exit 2 ;;
  esac
done
[[ -n $pr && -n $body_file ]] || { usage >&2; exit 2; }
[[ -f $body_file ]] || { echo "body file not found: $body_file" >&2; exit 2; }
[[ -n $repo ]] || repo=$(gh repo view --json nameWithOwner -q .nameWithOwner)

marker='<!-- pr_publish:images -->'
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
blocked=0

# --- PR guard -------------------------------------------------------------
pr_json=$(gh pr view "$pr" -R "$repo" --json isDraft,author,state,url)
me=$(gh api user -q .login)
author=$(jq -r .author.login <<<"$pr_json")
echo "PR: $(jq -r .url <<<"$pr_json") ($(jq -r .state <<<"$pr_json"), draft=$(jq -r .isDraft <<<"$pr_json"), author=$author)"
guard=()
[[ $(jq -r .isDraft <<<"$pr_json") == true ]] || guard+=("not a draft")
[[ $author == "$me" ]] || guard+=("authored by $author, not $me")
if ((${#guard[@]})); then
  if [[ -n $confirm ]]; then echo "guard: ${guard[*]} (confirmed)"; else echo "guard: ${guard[*]}; refusing to publish without confirm"; blocked=1; fi
fi

# --- banned phrases (pr-description skill) --------------------------------
# Checks run on the prose as written (line numbers match the body file), not on the image table.
cp "$body_file" "$work/prose.md"
blocks=0 warns=0
while IFS=$'\t' read -r severity reason pattern; do
  [[ -z $severity || $severity == \#* ]] && continue
  rc=0
  matches=$(grep -nP -- "$pattern" "$work/prose.md") || rc=$?
  ((rc > 1)) && { echo "banned.tsv pattern failed (grep exit $rc): $pattern" >&2; exit 2; }
  while IFS= read -r m; do
    [[ -z $m ]] && continue
    if [[ $severity == block ]]; then blocks=$((blocks + 1)); else warns=$((warns + 1)); fi
    echo "  $severity line ${m%%:*}: $reason: ${m#*:}"
  done <<<"$matches"
done <"$PR_PUBLISH_PATTERNS"
echo "banned: $blocks blocking, $warns warnings (warnings: fix the line, or keep it if it is not what the rule means)"
((blocks)) && blocked=1

# --- vale (global config, writing skill) ----------------------------------
# vale exits 1 when it has findings, >1 when it could not run.
rc=0
vale_json=$(vale --config "$HOME/.config/vale/.vale.ini" --output=JSON "$work/prose.md") || rc=$?
if ((rc > 1)) || [[ -z $vale_json ]] || ! jq -e 'type == "object"' <<<"$vale_json" >/dev/null 2>&1; then
  echo "vale failed (exit $rc): $vale_json" >&2
  exit 2
fi
vale_out=$(jq -r '[.[]] | add // [] | .[] | "  line \(.Line): \(.Severity) \(.Check): \(.Message)"' <<<"$vale_json")
if [[ -n $vale_out ]]; then echo "vale:"; echo "$vale_out"; else echo "vale: none"; fi
jq -e '[.[]] | add // [] | any(.Severity == "error")' <<<"$vale_json" >/dev/null && blocked=1

[[ -n $apply ]] && ((blocked)) && { echo "refused: fix the findings above (or pass confirm for the guard)"; exit 1; }

# --- images -> table ------------------------------------------------------
urls=()
if ((${#images[@]})); then
  grep -qxF "$marker" "$body_file" || { echo "images given but the body has no line '$marker'" >&2; exit 2; }
  labels=() captions=()
  declare -A cell
  videos=()
  for spec in "${images[@]}"; do
    IFS=$'\t' read -r path label caption <<<"$spec"
    [[ -f $path ]] || { echo "image not found: $path" >&2; exit 2; }
    case ${path,,} in *.mp4 | *.mov | *.webm) is_video=1 ;; *) is_video='' ;; esac
    if [[ -n $apply ]]; then
      url=$(gh attach "$path" -R "$repo")
      urls+=("$url")
    else
      url="(upload of $path)"
    fi
    [[ " ${labels[*]-} " == *" $label "* ]] || labels+=("$label")
    key="${caption:-}"
    found=0
    for c in "${captions[@]}"; do [[ $c == "$key" ]] && found=1; done
    ((found)) || captions+=("$key")
    # GitHub plays a video only from a bare URL on its own line, so videos go below the table.
    if [[ -n $is_video ]]; then
      videos+=("${label^}${caption:+, $caption}:"$'\n\n'"$url")
    else
      cell["$key|$label"]=$url
    fi
  done
  # Labels and captions that only have videos stay out of the table.
  tlabels=() tcaptions=()
  for l in "${labels[@]}"; do for c in "${captions[@]}"; do [[ -n ${cell["$c|$l"]-} ]] && { tlabels+=("$l"); break; }; done; done
  for c in "${captions[@]}"; do for l in "${labels[@]}"; do [[ -n ${cell["$c|$l"]-} ]] && { tcaptions+=("$c"); break; }; done; done
  rowcol=0
  [[ ${#tcaptions[@]} -gt 1 || -n ${tcaptions[0]-} ]] && rowcol=1
  {
  if ((${#tcaptions[@]})); then
    head='|'; sep='|'
    ((rowcol)) && { head+=' |'; sep+='---|'; }
    for l in "${tlabels[@]}"; do head+=" ${l^} |"; sep+='---|'; done
    echo "$head"; echo "$sep"
    for c in "${tcaptions[@]}"; do
      row='|'
      ((rowcol)) && row+=" $c |"
      for l in "${tlabels[@]}"; do
        u=${cell["$c|$l"]-}
        row+=" ${u:+<img width=\"800\" src=\"$u\">} |"
      done
      echo "$row"
    done
  fi
  for v in "${videos[@]}"; do printf '\n%s\n' "$v"; done
  } >"$work/table.md"
  awk -v m="$marker" -v t="$work/table.md" '$0 == m { while ((getline l < t) > 0) print l; next } { print }' "$body_file" >"$work/body.md"
else
  cp "$body_file" "$work/body.md"
fi

if [[ -z $apply ]]; then
  echo "dry run: nothing uploaded or edited$( ((blocked)) && echo "; publishing would be refused")"
  echo "--- body ---"
  cat "$work/body.md"
  exit "$blocked"
fi
# --- publish and verify ---------------------------------------------------
args=(--body-file "$work/body.md")
[[ -n $title ]] && args+=(--title "$title")
gh pr edit "$pr" -R "$repo" "${args[@]}" >/dev/null
echo "published"
gh pr view "$pr" -R "$repo" --json body -q .body >"$work/fetched.md"
failed=0
for u in "${urls[@]}"; do
  if gh attach download "$u" -O "$work/img" >/dev/null 2>&1 && [[ -s $work/img ]]; then
    echo "image ok: $u ($(stat -c %s "$work/img") bytes)"
  else
    echo "image FAILED to download: $u"; failed=1
  fi
  rm -f "$work/img"
done
# GitHub stores CRLF and gh adds a final newline; $(...) drops trailing newlines on both sides.
if diff -u --label intended --label fetched <(printf '%s\n' "$(tr -d '\r' <"$work/body.md")") \
  <(printf '%s\n' "$(tr -d '\r' <"$work/fetched.md")") >"$work/diff"; then
  echo "fetched body matches intended"
else
  echo "fetched body differs:"; cat "$work/diff"
fi
exit "$failed"
