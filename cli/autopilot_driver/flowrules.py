"""The rules of the user, read from the flow decision log, and the review that a rule drops.

A rule is an entry of the flow decision log (`decisions.jsonl`) with `by user` and a text
`rule: <name> [argument]`. The orchestrator writes it with
`AP log --flow F --kind decision --by user --text "rule: ..."`. The driver reads the rules with
no model:

    rule: skip-review [on|off]        end an external code review of a run at once on a Codex limit
    rule: skip-plan-review [on|off]   skip the plan review of a story plan
    rule: reviewer claude|codex       the reviewer of a story plan

The newest entry of a name wins, so `rule: skip-review off` ends an earlier `rule: skip-review`.
An unknown name, an argument that the name does not take and an entry by another sender are no
rule: they are ignored, and an earlier rule of the same name stays. Every decision job lists all
entries of the user (`decidejob.flow_rules`), so a decision model also sees a wish that is not in
this form.

`review_limit`, `rule_skips_review` and `review_dropped` say when a run does not wait for the
Codex limit of its external review. The supervisor and the watchdog both ask here.

Layer: it imports `common` and `patterns`, so the watchdog can read a rule.
"""
import collections
import re

from . import common
from .patterns import TRANSIENT_LIMIT_RE

SKIP_REVIEW, SKIP_PLAN_REVIEW, REVIEWER = 'skip-review', 'skip-plan-review', 'reviewer'
SWITCHES = {None: True, 'on': True, 'off': False}  # the arguments of a skip rule
REVIEWERS = ('claude', 'codex')
ARGUMENTS = {SKIP_REVIEW: SWITCHES, SKIP_PLAN_REVIEW: SWITCHES,
             REVIEWER: {name: name for name in REVIEWERS}}
# `rule: <name>` and at most one argument, in one line (the log keeps each text in one line)
RULE_RE = re.compile(r'rule:\s*([a-z][a-z-]*)(?:\s+([a-z]+))?')

Rule = collections.namedtuple('Rule', 'value text')  # text: the rule as the log has it


def parse(entries):
    """{name: Rule} of the entries of a decision log, oldest first: the newest entry of a name
    wins."""
    found = {}
    for entry in entries:
        if not isinstance(entry, dict) or entry.get('by') != 'user':
            continue
        text = common.one_line(entry.get('text'))
        match = RULE_RE.fullmatch(text.lower())
        if not match:
            continue
        name, argument = match.groups()
        values = ARGUMENTS.get(name)
        if values is None or argument not in values:
            continue  # an unknown name or argument: no rule
        found[name] = Rule(values[argument], text)
    return found


def rules(flow):
    """{name: Rule} of the decision log of the flow."""
    return parse(common.read_jsonl(common.flow_dir(flow) / 'decisions.jsonl'))


def skip_review(flow):
    """True when the user skips the external code review of the runs of the flow."""
    rule = rules(flow).get(SKIP_REVIEW)
    return bool(rule and rule.value)


def skip_plan_review(flow):
    """True when the user skips the plan review of the story plans of the flow."""
    rule = rules(flow).get(SKIP_PLAN_REVIEW)
    return bool(rule and rule.value)


def reviewer(flow):
    """The reviewer of the story plans that the user named (`claude` or `codex`), else None."""
    rule = rules(flow).get(REVIEWER)
    return rule.value if rule else None


def review_limit(meta, limit):
    """True for the Codex limit of the external review of a run."""
    return meta.get('kind') == 'run' and limit.get('tool') == 'codex' \
        and limit.get('phase') == 'external review'


def rule_skips_review(meta, limit):
    """True when `rule: skip-review` ends the external review at once on this limit. A short error
    is not such a limit."""
    flow = meta.get('flow')
    return bool(review_limit(meta, limit) and flow and skip_review(flow)
                and not TRANSIENT_LIMIT_RE.search(limit.get('pattern') or ''))


def review_dropped(meta, state):
    """True when the run of this state has no reason to wait for its limit: the limit holds the
    external review only, and the user dropped that review."""
    limit = state.get('limit') or {}
    return review_limit(meta, limit) \
        and bool(state.get('skip_external') or rule_skips_review(meta, limit))
