---
description: "Dates, PR numbers and machine names in code comments"
condition:
  # A date that says when something happened, not a sample value or a range end
  - '(?m)(?:^|\s)(?://|#|/?\*|--)\s.*(?!\b(?:before|after|from|since|until|than|to|e\.g\.|(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)[a-z]*)\s)\b[A-Za-z0-9.]+[)\]]?[,:]?\s\(?20[12]\d-[01]\d-[0-3]\d(?:[,;:)]|\.?$|\s[A-Za-z(])'
  - '(?m)(?:^|\s)(?://|#|/?\*|--)\s20[12]\d-[01]\d-[0-3]\d(?::|\s[A-Za-z(])'
  # A PR or issue number, unless the comment says when to remove the code
  - '(?m)(?:^|\s)(?://|#|/?\*|--)\s(?!.*\b(?:TODO|FIXME|until|once|remove|upstream)\b)(?:.*[\s(])?(?:(?:PR|MR)\s#?\d+|#\d{2,4})\b(?!\.\d)'
  - '(?m)(?:^|\s)(?://|#|/?\*|--)\s(?:.*[\s(])?GroundupDev\b'
globs: ["*.{ts,tsx,js,jsx,mjs,cjs,py,nix,sh,bash,zsh,go,rs,lua,luau,c,h,cpp,cs,java,kt,swift,ps1,psm1,sql,css,scss,tf,yml,yaml,toml,conf}", "Dockerfile*"]
scope: "tool:edit, tool:write"
interruptMode: never
repeatMode: after-gap
---

A comment you wrote has a date, a PR number or a machine name in it. That is history, and it lives in git and the PR.

Keep the comment only if it states something the code cannot: an invariant, a vendor quirk, a security reason. Then rewrite it as one line without the date, number or name. Otherwise delete it.
A date or name that is data the code handles (a sample value, a format) may stay.
