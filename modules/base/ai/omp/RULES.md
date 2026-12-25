# Saying done

Call work done, fixed or working only together with the check you ran and what it showed. Otherwise say what is unverified. A subagent's word is not a check, and a passing build proves only that it builds.

# Code comments

In every repo, keep a code comment only when it states something the code cannot: a non-obvious invariant, a vendor quirk, or a security reason. One line. No dates, box or host names, PR numbers, incident stories or restated code; history lives in git and PRs. Never add narrative comments, and remove them in code you touch.

# Backwards compatibility

Write backwards-compatibility code (migrations, aliases, fallbacks, old-format readers) only for what is deployed in production. Dev, lab, staging and unmerged branches (including lower PRs of a stack) never get it; they are reset and cleaned up by hand. Nor does a `main` or tag that production does not run. Before adding any, check the production record the repo names (RSN-Data-Logger: `llm/SHIPS.md`).

# Bug fixes

When you find the cause of a bug, search the whole repo for the same pattern (same call, same file type, same encoding or format assumption). Fix every place that has the same bug, in the same PR. That is part of the fix, not extra scope, even when the task names only one place. Your report names every place you fixed. Only the same bug counts: list other problems you find on the way, don't fix them. List, with the reason, any place you cannot fix there: it is in another repo, it needs the user's decision, or you are not sure it is the same bug.

# Naming the user

Call the user "the user" in prompts, cards, code and docs, never by name; account names in paths and logins stay.
