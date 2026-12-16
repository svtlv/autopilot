# Backlog navigation

Deferred work, one file per item: `docs/backlog/<YYYYMMDD>-<slug>.md`. The linked records hold the requirements and priority decisions. A fixed item is removed with `git rm` in the commit that fixes it.

## Actionable (`worth: yes`)

## Later (`worth: later`)

1. [Stop the tests from reading `.autopilot/config` of the checkout](20261216-autopilot-tests-read-the-repository-config.md) (P3).
   A value that someone commits there changes the result of many tests.
2. [Make `set-docs` and `doc_drift` skip hidden Markdown files like the wrapper](20261216-set-docs-counts-hidden-markdown-files.md) (P3).
   The Bash wrapper skips `.notes.md`; the driver counts it. The Windows wrapper counts it too.
3. [Remove the `--worker` flags of the chat commands](20261216-remove-the-worker-flags-of-the-chat-commands.md) (P3).
   No flow starts a chat worker, but `next`, `wait`, `question wait` and others still take the flag.
4. [Remove the step of the claim and end the claims of old chat workers](20261216-remove-the-step-of-the-claim-and-end-old-worker-claims.md) (P3).
   `flows.claim` is only called with no step now, and an old flow can still show a chat worker as `working`.

## Not worth doing now (`worth: no`)
