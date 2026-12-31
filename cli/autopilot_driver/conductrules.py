"""The answers of the rules of the user to the plan review prompts (Story 11, open question 21).

`flowrules` has the form of a rule and reads the rules from the flow decision log.

`review_answer` gives the answer of a plan review prompt (the reviewer pick or the findings
question) from the rules, in the form of `supervisor.prompts.fallback_answer`: (send, summary,
reason). It answers only with an option that the prompt offers, else it gives None, and the
caller starts a `review-choice` decision.

`no_start_answer` gives the answer of the same two prompts when no decision start is left for the
story (Story 14): the findings question takes `All findings`, the reviewer pick takes its default.
A rule of the user comes first. With no such answer the caller asks the queue.

Layer: it imports `answers`, `flowrules` and `patterns`.
"""
from . import answers
from .flowrules import REVIEWER, rules, SKIP_PLAN_REVIEW
from .patterns import REVIEW_ALL, REVIEW_EXTERNAL, REVIEW_NONE, REVIEW_SAME, REVIEW_SKIP


def option_of(name, executor, external_tool):
    """The option of the reviewer pick that runs the CLI name: the same agent is the executor of
    the plan session, the external reviewer is the external review tool of the runner."""
    if name == executor:
        return REVIEW_SAME
    if name == external_tool:
        return REVIEW_EXTERNAL
    return None


def choose(waiting, option, reason):
    """(send, summary, reason) of the offered option, else None."""
    options = list(waiting.get('options') or [])
    if option not in options:
        return None
    send, summary = answers.to_runner(waiting, answers.answer_to(
        waiting.get('kind'), options, answers.PROMPT_WORDS, choice=options.index(option) + 1))
    return send, summary, reason


def review_answer(flow, waiting, executor='claude', external_tool='codex'):
    """(send, summary, reason) of a plan review prompt of a story plan from the rules of the
    user, or None when no rule answers it (or the prompt does not offer the answer).

    The reviewer pick: `skip-plan-review` gives `Skip review`; `reviewer` gives the option that
    runs that CLI (executor: of the plan session, external_tool: the external review tool of the
    runner). When the default of the pick is `Skip review` (a review round revised the plan
    already, or no reviewer is usable), `reviewer` keeps it: the rule names the reviewer, not the
    number of rounds. The findings question: `skip-plan-review` gives `None` (no finding is
    applied). A design review prompt (the noun `design`) gets no answer here."""
    review = waiting.get('review') or {}
    if waiting.get('kind') not in ('question', 'choice') or review.get('noun') == 'design' \
            or review.get('step') not in ('pick', 'apply'):
        return None
    found = rules(flow)
    skip = found.get(SKIP_PLAN_REVIEW)
    if skip and skip.value:
        option = REVIEW_SKIP if review['step'] == 'pick' else REVIEW_NONE
        return choose(waiting, option, f'the rule of the user: {skip.text}')
    named = found.get(REVIEWER)
    if review['step'] != 'pick' or not named:
        return None
    default = review.get('default') or {}
    if default.get('answer') == REVIEW_SKIP:
        return choose(waiting, REVIEW_SKIP,
                      f"the rule of the user: {named.text}; {default.get('reason')}")
    return choose(waiting, option_of(named.value, executor, external_tool),
                  f'the rule of the user: {named.text}')


def no_start_answer(waiting, reason):
    """(send, summary, reason) of a plan review prompt that the driver answers with no model, since
    no decision start is left for its story, or None when the prompt offers no such answer: the
    findings question takes `All findings` (`apply`), the reviewer pick takes the default of the
    prompt (`pick`). A design review prompt gets no answer here."""
    review = waiting.get('review') or {}
    if waiting.get('kind') not in ('question', 'choice') or review.get('noun') == 'design':
        return None
    if review.get('step') == 'apply':
        return choose(waiting, REVIEW_ALL, reason)
    if review.get('step') == 'pick':
        return choose(waiting, (review.get('default') or {}).get('answer'), reason)
    return None
