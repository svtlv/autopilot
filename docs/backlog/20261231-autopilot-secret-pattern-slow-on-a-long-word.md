---
worth: yes
added: 2026-12-31
where: cli/autopilot_driver/ini.py (ASSIGN_RE, scrub), cli/autopilot_driver/busstore.py (_secret)
finding_key: autopilot-secret-pattern-slow-on-a-long-word
priority: P3
---
# Make the secret pattern fast for a text with a very long word

## Evidence

`ini.ASSIGN_RE` looks for `name=value` in a line. For a word with no `=` or `:` after it, the search starts again at each letter and reads the rest of the word each time. So the time grows with the square of the length. One search in a word of letters, measured on a loaded computer:

| Letters | Time |
|---|---|
| 1,000 | 0.3 s |
| 2,000 | 1.5 s |
| 4,000 | 3.6 s |

A test that posted a word of 20,000 letters with the author `owner` did not end in 45 seconds. `AP bus say` of the owner has no limit for its text, so it can wait as long. `ini.scrub` uses the same pattern for error lines, change requests and the input of the report model. A long word there, such as a base64 text, can hold the driver.

An agent of the message bus is not affected: its text has 500 characters at most, and this check comes before the filter.

## Acceptance criteria

- [ ] `ini.scrub` and `busstore.secret_class` need less than one second for a word of 100,000 letters.
- [ ] The two functions find the same secrets as before, also `1token=<value>` and a secret inside the value of another name.
- [ ] A test measures the number of steps or uses a large text, and it does not depend on the load of the computer.
