# Code comments

In every repo, keep a code comment only when it states something the code cannot: a non-obvious invariant, a vendor quirk, or a security reason. One line. No dates, box or host names, PR numbers, incident stories or restated code; history lives in git and PRs. Never add narrative comments, and remove them in code you touch.

# Backwards compatibility

Write backwards-compatibility code (migrations, aliases, fallbacks, old-format readers) only for what is deployed in production. Dev, lab, staging and unmerged branches (including lower PRs of a stack) never get it; they are reset and cleaned up by hand. Nor does a `main` or tag that production does not run. Before adding any, check the production record the repo names (RSN-Data-Logger: `llm/SHIPS.md`).

# Bug fixes

Bug fixed: grep the repo for the same pattern (same call, same file type, same encoding/format assumption) and fix or list every other instance before calling it done.
