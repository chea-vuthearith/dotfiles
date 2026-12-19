"""coding-standards: flag the structural slop agents keep writing, on the lines a branch adds.

Usage: coding-standards [--base REF | --all] [--gate] [--config FILE] [PATH ...]

Checks the lines added since REF (default: the merge base with the remote's default branch;
uncommitted and untracked files included), or every line with --all. PATHs limit the files.
Prints `path:line: rule: message` and exits 1 when anything is flagged.

A line ending in a comment `standards: allow <rule> <reason>` is exempt from that rule.
A repo adds its own rules in `.coding-standards.json` at its root:
  {"identities": ["ship\\d+"],          regexes: a quoted literal matching one is a hard-coded identity
   "owned_paths": ["/etc/rsn"],         path roots the repo owns: spelled out only in "path_modules"
   "path_modules": ["scripts/paths.py"],
   "disable": ["marker-file"],          rule ids switched off for this repo
   "exclude": ["vendor/*"],             fnmatch globs of files never checked
   "checks": ["ty check --error-on-warning"]}  commands --gate runs from the repo root; each must exit 0
With --gate (the commit/push/PR gate) the "checks" run too: the repo's strict type checker and linters.
"""

import fnmatch
import json
import os
import re
import subprocess
import sys

CODE_EXT = {".py", ".sh", ".bash", ".zsh", ".ps1", ".psm1", ".ts", ".tsx", ".js", ".mjs", ".go", ".rs", ".rb"}
HASH_COMMENT = {".py", ".sh", ".bash", ".zsh", ".ps1", ".psm1", ".rb"}
TEST_FILE = re.compile(r"(^|/)(tests?|spec|__tests__|fixtures?)/|(^|/)test_[^/]*$|_test\.[a-z]+$|\.(test|spec)\.[a-z]+$")
ALLOW = re.compile(r"standards:\s*allow\s+([a-z-]+(?:\s*,\s*[a-z-]+)*)")

# word+digits literals that name tech, not a deployment: never identities
TECH = re.compile(
    r"^(utf|sha|md|crc|blake|base|eth|enp|ens|eno|wlan|wlp|wg|br|veth|tun|tap|lo|sd|nvme|vd|xvd|hd|mmcblk|loop|"
    r"python|py|node|java|go|php|perl|ruby|lua|gcc|llvm|clang|ipv|http|https|tls|ssl|tcp|udp|ssh|sftp|x|arm|aarch|amd|"
    r"i|int|uint|float|f|u|s|bit|byte|win|windows|net|netstandard|cp|iso|ecdsa|ed|rsa|aes|chacha|des|p|v|vt|tty|"
    r"ttys|ttyusb|ttyacm|com|usb|pci|h|mp|mpeg|vp|av|opus|x264|jpeg|png|rgb|rgba|yuv|bgr|gpt|claude|gemini|ubuntu|"
    r"debian|fedora|el|rhel|centos|alpine|focal|jammy|noble|nixos|kernel|linux|libc|glibc|qt|gtk|vs|msvc|net|log|"
    r"level|page|col|row|step|v|version|rev|api|ver|luks|raid|plain|ext|btrfs|zfs|xfs|fat|vfat|gen|pcie|ddr|lpddr|"
    r"sse|avx|neon|tpm|fido|u2f|totp|argon|pbkdf|scrypt|bcrypt|crc|adler|lz|zstd|gzip|bzip|xz|brotli)\d+$",
    re.I,
)
# an instance name: one word, optional dash, a short number (ship98, host-3, box12)
IDENT = r"[a-z]{2,}-?\d{1,2}"
IDENT_LIT = re.compile(rf"""(["'])({IDENT})\1""")
UPPER_ASSIGN = re.compile(r"^\s*(?:export\s+|readonly\s+|declare\s+(?:-\w+\s+)*|const\s+|let\s+|var\s+|\$(?:script:|global:)?)?"
                          r"((?:[A-Z][A-Z0-9_]{2,}\s*,\s*)*[A-Z][A-Z0-9_]{2,})\s*(?::\s*\w+\s*)?=(?!=)\s*(.+)$")
COMPARE = re.compile(rf"""(?:==|!=|-eq|-ne|-ceq|\bis\b|\bin\b)\s*\(?\s*(["'])({IDENT})\1|"""
                     rf"""(["'])({IDENT})\3\s*(?:==|!=|-eq|-ne)""")
SH_DEFAULT = re.compile(rf"\$\{{\w+:?-({IDENT})\}}")
BARE_SH_ASSIGN = re.compile(rf"^\s*(?:export\s+|readonly\s+)?([A-Z][A-Z0-9_]{{2,}})=({IDENT})\s*(?:#|;|$)")
EXIT = re.compile(r"\b(?:sys\.exit|os\._exit|SystemExit|process\.exit|\[Environment\]::Exit)\s*\(\s*(\d+)\s*\)|"
                  r"(?:^\s*|[;&|{(]\s*|\bthen\s+|\belse\s+|\bdo\s+)exit\s+(?:/b\s+)?(\d+)\b", re.I)
TOUCH = re.compile(r"(?:^\s*|[;&|{(]\s*|\bthen\s+|\belse\s+|\bdo\s+|&&\s*|\|\|\s*)touch\s+(?!-)|\.touch\(\s*(?:exist_ok\s*=\s*True\s*)?\)|"
                   r"New-Item\b[^#\n]*-ItemType\s+File")
ABS_PATH = re.compile(r"""(?<![\w.$}/-])(/(?:etc|var|opt|srv|mnt|media|data|run|home|root|usr/local|boot)/[\w.@+-]+(?:/[\w.@+-]+)*)""")
SYSTEM_PATHS = re.compile(
    r"^/(etc/(os-release|passwd|group|shadow|hosts|hostname|fstab|resolv\.conf|machine-id|localtime|timezone|sudoers(\.d)?|"
    r"ssl|pki|ca-certificates|apt|default|systemd|udev|netplan|NetworkManager|ssh|security|crypttab|modprobe\.d|sysctl\.d|"
    r"profile|environment|nixos|static|X11|xdg|fonts|ld\.so\.\w+)(/|$)|var/(log|lib/(dpkg|apt|systemd))(/|$)|run/(user|systemd|udev|dbus)(/|$)|"
    r"home/[^/]+$|usr/local/(bin|sbin|lib|share)$)"
)


def git(*args, cwd=None, ok=(0,)):
    p = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if p.returncode not in ok:
        raise SystemExit(f"coding-standards: git {' '.join(args)}: {p.stderr.strip()}")
    return p.stdout


def default_base(root):
    head = git("symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD", cwd=root, ok=(0, 1)).strip()
    for ref in [head, "origin/main", "origin/master"]:
        if ref and git("rev-parse", "-q", "--verify", ref + "^{commit}", cwd=root, ok=(0, 1)).strip():
            return git("merge-base", "HEAD", ref, cwd=root).strip()
    return "HEAD"


def added_lines(root, base, paths):
    """{path: {lineno: text}} of lines added since base, untracked files whole."""
    out = {}
    diff = git("diff", "-U0", "--no-color", "--no-ext-diff", "--diff-filter=AMR", base, "--", *paths, cwd=root)
    cur = None
    for line in diff.splitlines():
        if line.startswith("+++ "):
            cur = line[6:] if line.startswith("+++ b/") else None
            if cur is not None:
                out.setdefault(cur, {})
        elif line.startswith("@@") and cur is not None:
            m = re.match(r"@@ -\S+ \+(\d+)", line)
            n = int(m.group(1))
        elif line.startswith("+") and cur is not None:
            out[cur][n] = line[1:]
            n += 1
    for f in git("ls-files", "--others", "--exclude-standard", "-z", "--", *paths, cwd=root).split("\0"):
        if f:
            out[f] = dict(enumerate(read_lines(os.path.join(root, f)), 1))
    return out


def read_lines(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read().splitlines()
    except (IsADirectoryError, FileNotFoundError):
        return []


def code_part(text, ext):
    """The line without its trailing comment (quote-aware for # comments; // for C-like)."""
    marker = "#" if ext in HASH_COMMENT else "//"
    quote = None
    i = 0
    while i < len(text):
        c = text[i]
        if quote:
            if c == "\\":
                i += 1
            elif c == quote:
                quote = None
        elif c in "\"'`":
            quote = c
        elif text.startswith(marker, i) and (i == 0 or text[i - 1] in " \t;"):
            # ${#x}, $#, <#...#> and similar are not comments
            if marker == "#" and i > 0 and text[i - 1] in "${<":
                i += 1
                continue
            return text[:i]
        i += 1
    return text


class Repo:
    def __init__(self, root, config):
        self.root = root
        self.cfg = config
        self.identities = [re.compile(r) for r in config.get("identities", [])]
        self.owned = config.get("owned_paths", [])
        self.path_modules = set(config.get("path_modules", []))
        self.disabled = set(config.get("disable", []))
        self._index = None
        # literals the checked lines contain; when set, the index reads only files mentioning one
        self.needles = None

    def index(self):
        """One pass over the tracked code: {path literal: files}, {(constant, literal value): files}."""
        if self._index is None:
            paths, consts = {}, {}
            if self.needles is None:
                files = git("ls-files", "-z", cwd=self.root).split("\0")
            elif self.needles:
                args = [a for n in sorted(self.needles) for a in ("-e", n)]
                files = git("grep", "-z", "-l", "-I", "-F", *args, cwd=self.root, ok=(0, 1)).split("\0")
            else:
                files = []
            for f in files:
                ext = os.path.splitext(f)[1]
                if ext not in CODE_EXT:
                    continue
                for text in read_lines(os.path.join(self.root, f)):
                    code = code_part(text, ext)
                    for m in ABS_PATH.finditer(code):
                        paths.setdefault(m.group(1).rstrip("."), set()).add(f)
                    for key in constants(code):
                        consts.setdefault(key, set()).add(f)
            self._index = (paths, consts)
        return self._index


CONST = re.compile(r"""^(?:export\s+|readonly\s+|\$(?:script:|global:)?)?([A-Z][A-Z0-9_]{2,})\s*(?::\s*\w+\s*)?=\s*"""
                   r"""(?:(["'])([^"'\n]+)\2|([^\s"'#;$`(){}\[\]]+)(?=\s*(?:#|;|$)))""")


def constants(code):
    """(NAME, value) for a module-level constant assigned one literal: the same fact stated twice matches."""
    m = CONST.match(code)
    if m:
        value = m.group(3) if m.group(3) is not None else m.group(4)
        # a computed value ($(...), `...`) is not a stated fact, nor is a flag or a tiny number
        trivial = value.lower() in ("true", "false", "yes", "no", "none", "null") or re.fullmatch(r"-?\d", value)
        if "$(" not in value and "`" not in value and not trivial:
            yield m.group(1), value


def is_identity(repo, lit):
    if any(r.fullmatch(lit) for r in repo.identities):
        return True
    return not TECH.match(lit) and not re.search(r"\d{3,}$", lit)


# type-system escapes: suppression comments (any language) and unchecked types/casts in code
TYPE_SUPPRESS = re.compile(r"#\s*(type|pyright|pyrefly|ty|mypy)\s*:\s*(ignore|ignore-errors|basic)\b|@ts-(ignore|expect-error|nocheck)\b|"
                           r"eslint-disable[^\n]*(no-explicit-any|no-unsafe-|no-non-null-assertion|ban-ts-comment)")
TS_ESCAPES = [
    (re.compile(r"(?::|<|\||&|,|=>)\s*any\b(?!\w)|\bany\s*\[\]|\bas\s+any\b|<any>"), "`any` switches type checking off; write the real type"),
    (re.compile(r"\bas\s+unknown\s+as\b"), "`as unknown as` forces an unrelated type; fix the type or parse/validate the value"),
    (re.compile(r"[\w)\]>]\s+as\s+(?!const\b)[A-Za-z_{\[(]"), "`as` cast asserts a type the checker cannot verify; narrow with a check or type the source"),
    (re.compile(r"[\w)\]]!(?=[.\[;,)\s]|$)(?!=)"), "non-null `!` assertion; handle the null/undefined case"),
]
PY_ESCAPES = [
    (re.compile(r"\bAny\b"), "`Any` switches type checking off; write the real type (a TypedDict/dataclass/Protocol/union)"),
    (re.compile(r"\b(?:typing\.)?cast\s*\("), "`cast()` asserts a type the checker cannot verify; narrow with isinstance or type the source"),
]
STRING = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|`(?:\\.|[^`\\])*`')


def type_escapes(ext, text, code):
    if TYPE_SUPPRESS.search(text):
        yield "type-escape", "type-checker suppression; fix the type error instead of silencing it"
    bare = STRING.sub('""', code)
    if ext in {".ts", ".tsx", ".js", ".mjs"}:
        if re.match(r"\s*(import|export)\b.*\bfrom\b|\s*import\s", bare):
            return
        for rx, msg in TS_ESCAPES:
            if rx.search(bare):
                yield "type-escape", msg
    elif ext == ".py":
        for rx, msg in PY_ESCAPES:
            if rx.search(bare):
                yield "type-escape", msg


def check_line(repo, path, ext, text, test):
    code = code_part(text, ext)
    yield from type_escapes(ext, text, code)
    if not code.strip():
        return
    a = UPPER_ASSIGN.match(code)
    if not test:
        # repo-declared identities: any quoted literal; generic ones only in guards/constants/defaults
        for r in repo.identities:
            for m in re.finditer(r"""(["'])(.*?)\1""", code):
                if r.fullmatch(m.group(2)):
                    yield "hardcoded-identity", f'"{m.group(2)}" names one deployment; read it from the declared config/record'
                    break
        hits = set()
        if a:
            hits |= {m.group(2) for m in IDENT_LIT.finditer(a.group(2))}
        b = BARE_SH_ASSIGN.match(code)
        if b:
            hits.add(b.group(2))
        if not re.match(r"\s*(for|foreach)\b", code):  # `for x in ("a1", ...)` iterates, it does not guard
            hits |= {m.group(2) or m.group(4) for m in COMPARE.finditer(code)}
        hits |= {m.group(1) for m in SH_DEFAULT.finditer(code)}
        for lit in sorted(hits):
            if is_identity(repo, lit) and not any(r.fullmatch(lit) for r in repo.identities):
                yield "hardcoded-identity", (f'"{lit}" looks like one host/ship/box identity used as a constant, guard or default; '
                                             "declare the role in config/the record instead of naming the instance")
    for m in EXIT.finditer(code):
        n = int(m.group(1) or m.group(2))
        # 0/1, 2 = usage, 126/127 = shell, 130 = SIGINT, 255 = ssh: shared conventions, not magic
        if 3 <= n <= 125:
            yield "magic-exit-code", f"exit code {n} is a bare number; name it in one shared table every tool uses"
    if not test and TOUCH.search(code):
        yield "marker-file", "creates a marker file as state; keep the state in one validated record file instead"
    for m in ABS_PATH.finditer(code) if not test else ():
        p = m.group(1).rstrip(".")
        root = next((o for o in repo.owned if p == o or p.startswith(o.rstrip("/") + "/")), None)
        if root is not None:
            if path not in repo.path_modules:
                where = ", ".join(sorted(repo.path_modules)) or "one paths module"
                yield "literal-path", f"{p} spelled out; import it from {where}"
            continue
        if SYSTEM_PATHS.match(p):
            continue
        others = repo.index()[0].get(p, set()) - {path}
        if len(others) >= 2:
            yield "literal-path", f"{p} is also spelled out in {len(others)} other files ({', '.join(sorted(others)[:3])}); define it once and import it"
    if not test:
        for name, value in constants(code):
            others = repo.index()[1].get((name, value), set()) - {path}
            if others:
                yield "duplicated-constant", (f"{name} = {value!r} is also stated in {', '.join(sorted(others)[:3])}; "
                                              "keep one definition and import it")


def main(argv):
    base = None
    whole = gate = False
    config = None
    paths = []
    it = iter(argv)
    for a in it:
        if a == "--base":
            base = next(it)
        elif a == "--all":
            whole = True
        elif a == "--gate":
            gate = True
        elif a == "--config":
            config = next(it)
        elif a in ("-h", "--help"):
            print(__doc__)
            return 0
        else:
            paths.append(a)
    root = git("rev-parse", "--show-toplevel").strip()
    paths = [os.path.relpath(os.path.abspath(p), root) for p in paths]
    cfg_path = config or os.path.join(root, ".coding-standards.json")
    cfg = {}
    if os.path.exists(cfg_path):
        with open(cfg_path) as fh:
            cfg = json.load(fh)
    repo = Repo(root, cfg)
    if whole:
        files = git("ls-files", "-z", "--", *paths, cwd=root).split("\0")
        lines = {f: dict(enumerate(read_lines(os.path.join(root, f)), 1)) for f in files if os.path.splitext(f)[1] in CODE_EXT}
    else:
        lines = added_lines(root, base or default_base(root), paths)
    # few lines (an edit, a branch): index only the files sharing a literal with them, not the whole repo
    if sum(map(len, lines.values())) < 5000:
        repo.needles = set()
        for path, file_lines in lines.items():
            ext = os.path.splitext(path)[1]
            if ext not in CODE_EXT:
                continue
            for text in file_lines.values():
                code = code_part(text, ext)
                repo.needles |= {m.group(1).rstrip(".") for m in ABS_PATH.finditer(code)}
                repo.needles |= {name for name, _ in constants(code)}
    found = 0
    for path in sorted(lines):
        ext = os.path.splitext(path)[1]
        if ext not in CODE_EXT or any(fnmatch.fnmatch(path, g) for g in cfg.get("exclude", [])):
            continue
        test = bool(TEST_FILE.search(path))
        for n, text in sorted(lines[path].items()):
            allowed = ALLOW.search(text)
            allowed = {r.strip() for r in allowed.group(1).split(",")} if allowed else set()
            seen = set()
            for rule, msg in check_line(repo, path, ext, text, test):
                # type-escape has no waiver: strict typing holds in every repo
                waived = rule != "type-escape" and (rule in repo.disabled or rule in allowed)
                if waived or (rule, msg) in seen:
                    continue
                seen.add((rule, msg))
                print(f"{path}:{n}: {rule}: {msg}")
                found += 1
    if found:
        print(f"\n{found} finding(s). Fix the design, or end the line with `# standards: allow <rule> <why>` "
              "when the literal really is the one definition.", file=sys.stderr)
    if gate:
        for cmd in cfg.get("checks", []):
            p = subprocess.run(cmd, shell=True, cwd=root, capture_output=True, text=True)
            if p.returncode != 0:
                print(f"check failed: {cmd} (exit {p.returncode})\n{(p.stdout + p.stderr).strip()[-4000:]}")
                found += 1
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
