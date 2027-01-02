---
worth: yes
added: 2027-01-01
where: cli/autopilot_driver/busshim.py (parse)
finding_key: autopilot-bus-say-equals-form-of-to
priority: P3
---
# Take `--to=ADDRESS` as an address in `autopilot-bus say`

## Evidence

`parse` knows only `--to ADDRESS` as two arguments. It reads `--to=ADDRESS` as the text of the message. With the text on standard input in a POSIX shell, `autopilot-bus say --to=<flow>/1` posts the words `--to=<flow>/1` to the whole channel. The command never reads the message, and the agent gets `Posted`.

The `.cmd` shim refuses this line, so the fault does not occur in PowerShell and `cmd`. The rules of the chat show the two-argument form only. A code review found this on 2027-01-01.

## Acceptance criteria

- [ ] `say --to=ADDRESS` posts to the address, or the command refuses it with the usage line.
- [ ] A test gives the text on standard input with this form.
