---
name: homelab-jj-workflow
description: >-
  Use this skill whenever preparing to edit, lint, commit, or push changes in the
  homelab repository, especially when checking for concurrent agent work in jj.
---

# Safe `jj` Multi-Agent Commit & Push Workflow

## Steps

1. Inspect the primary workspace state without modifying `@`:
   ```bash
   jj --no-pager status
   jj --no-pager log -r 'ancestors(main, 3) | @' -n 6
   ```
2. If `@` has uncommitted work from another agent (or to stay cleanly isolated), fetch `main` and create a temporary workspace:
   ```bash
   TMP=$(mktemp -d)
   chmod 0700 "$TMP"
   jj --no-pager git fetch
   jj --no-pager workspace add "$TMP/ws" --name "<short-topic>" -r main
   ```
3. Make edits inside `$TMP/ws`, verify diffs (`jj --no-pager -R "$TMP/ws" diff`), and run validation before committing:
   ```bash
   (cd "$TMP/ws/kubernetes" && task lint)
   ```
4. Commit with a clear message **ending in a period `.`**, advance `main`, push, and clean up:
   ```bash
   jj --no-pager -R "$TMP/ws" describe -m "Concise summary ending with a period."
   jj --no-pager -R "$TMP/ws" bookmark set main -r @
   jj --no-pager -R "$TMP/ws" git push --bookmark main
   jj --no-pager workspace forget "<short-topic>"
   rm -rf "$TMP"
   jj --no-pager status
   ```
