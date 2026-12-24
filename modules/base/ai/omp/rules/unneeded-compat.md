---
description: "Backwards-compatibility code for something production does not run"
condition:
  - '(?i)(?<!\b(?:no|not|non|without|never|drop|drops|breaks)[ -])\bbackwards?[ -]compat'
  - '(?i)\b(?:compat(?:ibility)?|legacy|deprecated)[ -](?:alias|shim|wrapper|layer|fallback|reader)\b'
  - '(?i)\b(?:alias|shim|fallback|falls? back|(?:kept|support) for)\b.{0,30}\b(?:old|older|legacy|former|previous) (?:name|key|path|format|config|client|caller|version|install|schema|field)s?\b'
  - '(?i)\b(?:old|older|legacy|former|previous) (?:name|key|path|format|config|client|caller|version|install|schema|field)s? (?:still|keeps?) (?:work|accept|read|support|load|pars)'
  - '\b(?:migrate|read|parse|load|convert|upgrade)_?(?:[Ll]egacy|[Oo]ld)(?:[A-Z_]\w*)?\s*\('
globs: ["*.{ts,tsx,js,jsx,mjs,cjs,py,nix,sh,bash,zsh,go,rs,lua,luau,c,h,cpp,cs,java,kt,swift,ps1,psm1,sql,css,scss,tf,yml,yaml,toml,conf}", "Dockerfile*"]
scope: "tool:edit, tool:write"
interruptMode: never
repeatMode: after-gap
---

This looks like backwards-compatibility code. It is allowed only for what production runs today. Dev, lab, staging, unmerged branches and a `main` that is not deployed never get it.

Check the production record the repo names (RSN-Data-Logger: `llm/SHIPS.md`). If production does not have the old form, remove this code and change every caller to the new form.
