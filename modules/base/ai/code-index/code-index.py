"""code-index: a per-worktree code index for agents (see ../agent-rules.md, "Code questions").

One SQLite file per git worktree, at `git rev-parse --git-path code-index.sqlite`, so every branch
and worktree has its own and nothing lands in the tree. Every command first refreshes it: files whose
size or mtime changed since the last run are re-read, deleted files are dropped. No daemon, no watcher.

Per file it stores a summary (Python module docstring, leading comment block of shell, PowerShell and
YAML files, first heading and paragraph of Markdown), the symbols universal-ctags finds (with the
docstring or the comment above each one) and the full text, in an FTS5 table ranked with BM25.

  code-index search WORDS...   files ranked for the words, each with its summary, matching symbols and lines
  code-index sym NAME          where NAME (or NAME* with a trailing *) is defined
  code-index outline FILE      a file's summary and symbols, in line order
  code-index status            index path, file and symbol counts
"""
import argparse
import ast
import json
import os
import re
import sqlite3
import subprocess
import sys

MAX_BYTES = 1 << 20  # larger files are data, not code
SUMMARY_CHARS = 400
SCHEMA = 2
STOP = set("""a an and are as at be by can do does for from how i in into is it its of on or
the their them then there these this to use used uses what when where which who why will with""".split())
# ctags language -> the comment marker of its line comments
LINE_COMMENT = {"Sh": "#", "Zsh": "#", "PowerShell": "#", "Yaml": "#", "Python": "#", "Nix": "#", "Ruby": "#",
                "Perl": "#", "Make": "#", "Iniconf": ";", "Lua": "--", "SQL": "--"}
SLASH_LANGS = {"C", "C++", "Go", "Rust", "Java", "JavaScript", "TypeScript", "CSharp", "Kotlin", "Swift"}


def git(root, *args):
    return subprocess.run(["git", "-C", root, *args], check=True, capture_output=True, text=True).stdout


def open_db(root):
    path = git(root, "rev-parse", "--path-format=absolute", "--git-path", "code-index.sqlite").strip()
    db = sqlite3.connect(path, timeout=60)
    db.execute("PRAGMA journal_mode=WAL")
    if db.execute("PRAGMA user_version").fetchone()[0] != SCHEMA:
        db.executescript("""
            DROP TABLE IF EXISTS files; DROP TABLE IF EXISTS symbols; DROP TABLE IF EXISTS fts;
            CREATE TABLE files(path TEXT PRIMARY KEY, mtime INTEGER, size INTEGER, lang TEXT, summary TEXT);
            CREATE TABLE symbols(path TEXT, name TEXT, kind TEXT, line INTEGER, scope TEXT, signature TEXT, doc TEXT);
            CREATE INDEX symbols_path ON symbols(path);
            CREATE INDEX symbols_name ON symbols(name COLLATE NOCASE);
            CREATE VIRTUAL TABLE fts USING fts5(path, summary, symbols, body, tokenize='porter unicode61');
        """)
        db.execute(f"PRAGMA user_version={SCHEMA}")
    return path, db


def list_files(root):
    out = git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    files = {}
    for rel in dict.fromkeys(p for p in out.split("\0") if p):
        try:
            st = os.lstat(os.path.join(root, rel))
        except FileNotFoundError:  # deleted but still in the index
            continue
        if st.st_size <= MAX_BYTES and os.path.isfile(os.path.join(root, rel)):
            files[rel] = (st.st_mtime_ns, st.st_size)
    return files


def run_ctags(root, paths):
    """ctags tags of `paths`, grouped by path, and each path's ctags language."""
    tags, langs = {}, {}
    if not paths:
        return tags, langs
    proc = subprocess.run(["ctags", "--output-format=json", "--fields=+nKSlZ", "--extras=-F", "-f", "-", "-L", "-"],
                          cwd=root, input="\n".join(paths), capture_output=True, text=True)
    for line in proc.stdout.splitlines():
        tag = json.loads(line)
        if tag.get("_type") != "tag":
            continue
        tags.setdefault(tag["path"], []).append(tag)
        langs.setdefault(tag["path"], tag.get("language", ""))
    return tags, langs


def leading_comment(lines, marker):
    """The comment block at the top of a file, after a shebang, blank lines and PowerShell <# #> fences."""
    out, i = [], 0
    while i < len(lines) and (not lines[i].strip() or lines[i].startswith("#!")):
        i += 1
    if i < len(lines) and lines[i].strip().startswith("<#"):  # PowerShell comment-based help
        while i < len(lines):
            text = lines[i].strip().removeprefix("<#")
            end = text.endswith("#>")
            text = text.removesuffix("#>").strip()
            if text and not text.startswith("."):
                out.append(text)
            i += 1
            if end:
                break
        return " ".join(out)
    while i < len(lines) and lines[i].lstrip().startswith(marker):
        out.append(lines[i].lstrip()[len(marker):].strip())
        i += 1
    return " ".join(t for t in out if t)


def markdown_summary(lines):
    title, para = "", []
    for line in lines:
        s = line.strip()
        if not title and s.startswith("#"):
            title = s.lstrip("#").strip()
        elif title and s and not s.startswith(("#", "|", "```", "<!--")):
            para.append(s)
        elif para:
            break
    return (title + ": " + " ".join(para)) if para else title


def python_docs(text):
    """Module docstring and {line: first docstring line} of every def/class."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return "", {}
    docs = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            doc = ast.get_docstring(node)
            if doc:
                docs[node.lineno] = " ".join(doc.split("\n\n")[0].split())
    return " ".join((ast.get_docstring(tree) or "").split("\n\n")[0].split()), docs


def comment_above(lines, lineno, marker):
    """The comment on the definition's line, or the comment lines right above it."""
    line = lines[lineno - 1] if 0 < lineno <= len(lines) else ""
    if marker and f" {marker} " in line:
        return line.split(f" {marker} ", 1)[1].strip()
    out, i = [], lineno - 2
    while marker and i >= 0 and lines[i].lstrip().startswith(marker):
        out.insert(0, lines[i].lstrip()[len(marker):].strip())
        i -= 1
    return " ".join(t for t in out if t)


def index_file(root, rel, tags, lang):
    with open(os.path.join(root, rel), "rb") as f:
        raw = f.read()
    if b"\0" in raw[:8192]:
        return None
    text = raw.decode("utf-8", "replace")
    lines = text.splitlines()
    marker = LINE_COMMENT.get(lang) or ("//" if lang in SLASH_LANGS else "#")
    defdocs = {}
    if lang == "Python" or rel.endswith(".py"):
        summary, defdocs = python_docs(text)
        summary = summary or leading_comment(lines, "#")
    elif lang in ("Markdown", "RMarkdown") or rel.endswith(".md"):
        summary = markdown_summary(lines)
    else:
        summary = leading_comment(lines, marker)
    symbols = []
    for t in tags:
        line = t.get("line", 0)
        doc = defdocs.get(line) or ("" if lang == "Markdown" else comment_above(lines, line, marker))
        symbols.append((rel, t["name"], t.get("kind", ""), line, t.get("scope", ""), t.get("signature", ""), doc[:300]))
    return lang, summary[:SUMMARY_CHARS], symbols, text


def refresh(root, db):
    files = list_files(root)
    known = {p: (m, s) for p, m, s in db.execute("SELECT path, mtime, size FROM files")}
    gone = [p for p in known if p not in files]
    changed = [p for p, st in files.items() if known.get(p) != st]
    if not gone and not changed:
        return
    tags, langs = run_ctags(root, changed)
    with db:
        for p in gone + changed:
            db.execute("DELETE FROM files WHERE path=?", (p,))
            db.execute("DELETE FROM symbols WHERE path=?", (p,))
            db.execute("DELETE FROM fts WHERE path=?", (p,))
        for p in changed:
            mtime, size = files[p]
            try:
                got = index_file(root, p, tags.get(p, []), langs.get(p, ""))
            except OSError:
                continue
            if got is None:  # binary: remember it so it is not re-read
                db.execute("INSERT INTO files VALUES(?,?,?,?,?)", (p, mtime, size, "binary", ""))
                continue
            lang, summary, symbols, text = got
            db.execute("INSERT INTO files VALUES(?,?,?,?,?)", (p, mtime, size, lang, summary))
            db.executemany("INSERT INTO symbols VALUES(?,?,?,?,?,?,?)", symbols)
            symtext = " ".join(f"{s[1]} {s[6]}" for s in symbols)
            db.execute("INSERT INTO fts VALUES(?,?,?,?)", (p, summary, symtext, text))


def phrases(args):
    """One phrase per argument: `nas "set key"` is NAS AND the words set, key next to each other.
    Stop words are dropped from one-word arguments, so a pasted question still works."""
    out = []
    for arg in args:
        toks = [t.lower() for t in re.findall(r"[A-Za-z0-9]+", arg.replace("_", " "))]
        if len(toks) == 1 and (toks[0] in STOP or len(toks[0]) < 2):
            continue
        if toks:
            out.append(toks)
    return out


def cmd_search(root, db, args):
    terms = phrases(args.words)
    if not terms:
        sys.exit("code-index search: no words to search for")
    quoted = ['"' + " ".join(p) + '"' for p in terms]
    rank = "SELECT path FROM fts WHERE fts MATCH ? ORDER BY bm25(fts, 6.0, 10.0, 4.0, 1.0) LIMIT ?"
    rows = [r[0] for r in db.execute(rank, (" AND ".join(quoted), args.k))]
    if len(rows) < args.k and len(terms) > 1:  # fill with files that have only some of the words
        rows += [r[0] for r in db.execute(rank, (" OR ".join(quoted), args.k * 2)) if r[0] not in rows]
    rows = [(p,) for p in rows[:args.k]]
    stems = [w[:max(4, len(w) - 2)] for p in terms for w in p]  # loose stems for the per-line pick below
    for (path,) in rows:
        lang, summary = db.execute("SELECT lang, summary FROM files WHERE path=?", (path,)).fetchone()
        print(f"== {path}  [{lang}]  {summary}")
        hits = []
        for name, kind, line, doc in db.execute(
                "SELECT name, kind, line, doc FROM symbols WHERE path=? ORDER BY line", (path,)):
            low = f"{name} {doc}".lower().replace("_", " ")
            n = sum(s in low for s in stems)
            if n:
                hits.append((n, line, f"  {line}: {kind} {name}" + (f" - {doc[:160]}" if doc else "")))
        for _, _, out in sorted(hits, key=lambda h: (-h[0], h[1]))[:args.symbols]:
            print(out)
        try:
            with open(os.path.join(root, path), encoding="utf-8", errors="replace") as f:
                lines = f.read().splitlines()
        except OSError:
            continue
        need = min(2, len(stems))
        best = []
        for i, line in enumerate(lines, 1):
            low = line.lower().replace("_", " ")
            n = sum(s in low for s in stems)
            if n >= need:
                best.append((n, i, line.strip()))
        for n, i, line in sorted(best, key=lambda b: (-b[0], b[1]))[:args.lines]:
            print(f"  {i}| {line[:200]}")


def cmd_sym(root, db, args):
    name = args.name
    if name.endswith("*"):
        rows = db.execute("SELECT * FROM symbols WHERE name LIKE ? ESCAPE '\\' ORDER BY path, line",
                          (name[:-1].replace("%", "\\%").replace("_", "\\_") + "%",))
    else:
        rows = db.execute("SELECT * FROM symbols WHERE name=? COLLATE NOCASE ORDER BY path, line", (name,))
    found = False
    for path, sym, kind, line, scope, sig, doc in rows:
        found = True
        where = f" in {scope}" if scope else ""
        print(f"{path}:{line}: {kind} {sym}{sig}{where}" + (f" - {doc}" if doc else ""))
    if not found:
        sys.exit(f"code-index: no symbol {name}")


def cmd_outline(root, db, args):
    rel = os.path.relpath(os.path.abspath(args.file), root)
    row = db.execute("SELECT lang, summary FROM files WHERE path=?", (rel,)).fetchone()
    if not row:
        sys.exit(f"code-index: {rel} is not indexed (not tracked, ignored, binary or over 1 MiB)")
    print(f"{rel}  [{row[0]}]  {row[1]}")
    for sym, kind, line, scope, sig, doc in db.execute(
            "SELECT name, kind, line, scope, signature, doc FROM symbols WHERE path=? ORDER BY line", (rel,)):
        print(f"  {line}: {kind} {sym}{sig}" + (f" [{scope}]" if scope else "") + (f" - {doc[:160]}" if doc else ""))


def cmd_status(root, db, args):
    files = db.execute("SELECT count(*) FROM files WHERE lang != 'binary'").fetchone()[0]
    syms = db.execute("SELECT count(*) FROM symbols").fetchone()[0]
    print(f"{args.db}: {files} files, {syms} symbols, {os.path.getsize(args.db) // 1024} KiB")


def main():
    ap = argparse.ArgumentParser(prog="code-index", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-C", dest="dir", default=".", help="a folder inside the worktree (default: .)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("search", help="files ranked for WORDS")
    s.add_argument("words", nargs="+")
    s.add_argument("-k", type=int, default=8, help="files to show (default 8)")
    s.add_argument("--symbols", type=int, default=4, help="matching symbols per file (default 4)")
    s.add_argument("--lines", type=int, default=3, help="matching lines per file (default 3)")
    sub.add_parser("sym", help="where NAME is defined").add_argument("name")
    sub.add_parser("outline", help="a file's summary and symbols").add_argument("file")
    sub.add_parser("status", help="index path and size")
    args = ap.parse_args()
    try:
        root = git(args.dir, "rev-parse", "--show-toplevel").strip()
    except subprocess.CalledProcessError:
        sys.exit(f"code-index: {args.dir} is not inside a git worktree")
    args.db, db = open_db(root)
    refresh(root, db)
    {"search": cmd_search, "sym": cmd_sym, "outline": cmd_outline, "status": cmd_status}[args.cmd](root, db, args)


if __name__ == "__main__":
    main()
