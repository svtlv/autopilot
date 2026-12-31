"""The fixed texts of the driver questions of the stories: the reasons, the options and the question
text. `stage_text` has the texts of the story stages (`conductstory`). `WITH_NO_PROOF` has the texts
of a story with no proof for its merge, which asks no question: `proof_key` gives its key, and
`write_problem` and `solve_problems` write the problem of the commit, also for the final request.
The texts hold ids and fixed words only, never repository text.

`conductend` uses them for a story (`ASKS`, `ask_text`), and `conductepicask` for the epic step
(`EPIC_ASKS`, `epic_text`). `conductend` keeps the same names for its callers and tests. Each question
of the epic step recommends the option that lets the flow go on, and a timer takes it one time. Only
`epic-user` has no such option.

Layer: it imports `ciwait`, `conductfail`, `conductfix`, `conductpush`, `conductrec`, `epicstory`,
`flows`, `prhost`, `retry` and `simplestory`. Only `conductstory`, `conductend`, `conductepicask`,
`conductepicend`, `conductepicpush`, `conductepic` and `publishretry` import it.
"""
from . import (
    ciwait, conductfail, conductfix, conductpush, conductrec, epicstory, flows, prhost, retry, simplestory)

CI, MERGE = conductfix.CI, conductfix.MERGE  # the events, and the `why` of their limit question
STOP_FLOW, TRY_AGAIN = 'Stop the flow', 'Try again'
LOG = 'the flow decision log has the reason'
ASKS = {  # why: the reason of the driver question; the options are the same for each one
    'publish': f'the publish of the story did not end with a pull request to merge; {LOG}',
    'merge': f'design merge refused the story; {LOG}',
    CI: f'the limit of the fix attempts for the failed checks is reached; {LOG}',
    MERGE: f'the limit of the fix attempts for the merge conflict is reached; {LOG}',
}
CI_OTHER = 'ci-other'  # an open question of an older driver: such a story is blocked now
WHYS = (*ASKS, CI_OTHER)  # the driver questions of a story (the field `why` of the question)
# why no check result permits the merge of a story: (what happened, the action of the owner, the list
# of the CI record that names the checks). The keys are results of a commit (`ciwait`), its cause
# `other-head`, and two cases of `conductend`
NO_REQUEST, REFUSED = 'no-request', 'refused'
WITH_NO_PROOF = {
    'failed': ('the checks failed, and no fix attempt is left', 'correct the failed checks',
               'failures'),
    'unavailable': ('a required check got no runner, or it was cancelled',
                    'make a runner available and start the check again', 'unavailable'),
    'unfinished': ('a required check did not end inside `ci_wait`',
                   'find out why the check does not end', 'unfinished'),
    'skip-refused': ('the host does not accept a skipped required check',
                     'run the skipped check, or change the rule of the branch', 'skipped'),
    'closed': ('the pull request is not open, and no merge of it has this commit',
               'open the request again or a new one, or run the publish command by hand', None),
    'unknown': ('the driver could not read the checks from the host',
                'look at the login of gh or glab and at the pull request', None),
    'no-network': ('the network was off for `network_wait`, so nobody could read the checks',
                   'connect the network, then look at the pull request', None),
    'other-head': ('the pull request has another commit than the published one',
                   'look at the branch of the pull request', None),
    NO_REQUEST: ('the story has no pull request, so nobody can read its checks',
                 'install gh or glab, log in, and queue the story again', None),
    REFUSED: ('design merge refused the story after its checks passed',
              'read the flow decision log, then queue the story again', None),
}
PROOF = 'ci'  # the class of the problem of a commit with no proof for its merge
FINISH = 'Finish with no pull request'
EPIC_PUBLISH, EPIC_NO_PR = 'epic-publish', 'epic-no-pr'
EPIC_USER = 'epic-user'  # only the user can act on the final pull request (the gate, Story 14)
# the `why` of `epic-user` for a final request with no proof (`prhost.proof`): its own texts
UNPROVED = 'unproved'
UNPROVED_REASON = f'the driver cannot prove the final pull request of the epic; {LOG}'
# the `why` of `epic-user` for a merged final request that lacks a part (`mergedrequest`)
MERGED_PARTS = 'merged-parts'
MERGED_REASON = f'the merged final pull request of the epic lacks a part; {LOG}'
GO_ON = 2  # the number of `Try again`: a timer takes it one time
EPIC_ASKS = {  # why: (options, reason, the number of the recommended option or None)
    EPIC_PUBLISH: ([STOP_FLOW, TRY_AGAIN], 'design publish was refused, the base could not be '
                   'merged into the epic branch, or a push to that branch could not be taken; '
                   f'{LOG}', GO_ON),
    EPIC_NO_PR: ([FINISH, TRY_AGAIN], 'the integration branch is pushed, and its pull request is '
                 f'not open; {LOG}', 1),
    CI: ([STOP_FLOW, TRY_AGAIN], 'the limit of the fix attempts for the failed checks of the '
         f'final pull request is reached; {LOG}', GO_ON),
    MERGE: ([STOP_FLOW, TRY_AGAIN], 'the limit of the fix attempts for the conflict of the final '
            f'pull request is reached; {LOG}', GO_ON),
    EPIC_USER: ([STOP_FLOW, TRY_AGAIN], 'only you can act on the final pull request (a login, a '
                f'lost network, a check that cannot run or a closed request); {LOG}', None),
}


def stage_text(why, flow, sid, session=None):
    """The fixed text of a driver question of the story stages: ids only, no repository text."""
    if sid == simplestory.SIMPLE_ID:
        return simplestory.ask_text(why, flow, session)
    if why == 'worktree':
        return (f'The conductor of flow {flow} could not open the worktree of story {sid}. '
                'Stop the flow, or try again?')
    if why == 'branch-gone':
        return (f'The worktree of story {sid} of flow {flow} is gone, and so is its branch. '
                'Restore the branch and try again, or stop the flow?')
    if why == 'plan-start':
        return (f'The conductor of flow {flow} could not start the plan session of story {sid}. '
                'Stop the flow, or try again?')
    if why == 'run-start':
        return (f'The conductor of flow {flow} could not start the run of story {sid}. '
                'Stop the flow, or try again?')
    if why == conductfail.WHY:
        return (f'The run {session} of story {sid} of flow {flow} failed, and no decision start '
                'is left for it. Stop the flow, or try again?')
    if why == conductfail.BUDGET:
        return (f'The run {session} of story {sid} of flow {flow} failed, and the story has no '
                f'decision start left. Resume it with AP resume {session}, or stop the flow?')
    if why == 'run-stopped':
        return (f'The run {session} of story {sid} of flow {flow} was stopped. Resume it with '
                f'AP resume {session}, keep the flow paused, or stop the flow? A stopped flow can '
                f'continue later with AP flow resume --flow {flow}.')
    return (f'The plan session {session} of story {sid} of flow {flow} ended with no plan that '
            'the runner can use. Stop the flow, or plan again?')


def epic_fix_text(why, flow):
    """The fixed text of the limit question of the fix cycle of the epic (`epicstory`): the flow id
    only. Its only options are `Stop the flow` and `Try again`."""
    text = {CI: f'The checks of the final pull request of the epic of flow {flow} failed, and no '
                'fix attempt is left.',
            MERGE: f'The final pull request of the epic of flow {flow} has a conflict with its '
                   'base, and no fix attempt is left.'}[why]
    return f'{text} Stop the flow, or try again?'


def cause_of(why, flow, sid):
    """The error text of the limit question of the fix cycle `why` of the story or the epic: the names
    of the failed checks, or the conflict files of the story. None for another question."""
    if why == CI:
        rec = conductrec.read(flow)
        entry = conductrec.commit(rec, (conductrec.story(rec, sid)['ci'] or {}).get('sha')) or {}
        names, text = [row.get('name') for row in entry.get('failures') or ()], 'failed checks'
    elif why == MERGE:
        step = ((flows.load_flow(flow) or {}).get('steps') or {}).get(sid) or {}
        names, text = step.get('conflicts') or (), 'files with a conflict'
    else:
        return None
    names = [name for name in names if name]
    return f"{text}: {', '.join(names)}" if names else None


def ask_text(why, flow, sid):
    """The fixed text of a driver question of a story: ids only."""
    if epicstory.is_epic(sid) and why in (CI, MERGE):
        return epic_fix_text(why, flow)
    text = {
        'publish': f'The conductor of flow {flow} could not publish story {sid}.',
        'merge': f'The conductor of flow {flow} could not merge story {sid}.',
        CI: f'The checks of the pull request of story {sid} of flow {flow} failed, and no fix '
            'attempt is left.',
        MERGE: f'The merge of story {sid} of flow {flow} has a conflict, and no fix attempt is '
               'left.'}[why]
    return f'{text} Stop the flow, or try again?'


def epic_text(why, flow, parts=''):
    """The fixed text of a driver question of the epic step. parts: the words of the parts that a
    merged request lacks (`mergedrequest.words`), for `MERGED_PARTS`."""
    if why == MERGED_PARTS:
        return (f'The final pull request of the epic of flow {flow} is merged, but it lacks a part: '
                f'{parts}. Run `AP design publish --flow {flow}`, open a new request of the epic '
                'branch on the host, then answer `Try again`. Stop the flow, or try again?')
    if why in (CI, MERGE):
        return epic_fix_text(why, flow)
    if why == UNPROVED:
        return (f'The driver cannot prove the final pull request of the epic of flow {flow}: its '
                'state, its base branch, its head or a story merge does not agree. Stop the flow, '
                'or try again?')
    if why == EPIC_USER:
        return (f'The final pull request of the epic of flow {flow} needs you: only you can act on '
                'its checks or on the request. Stop the flow, or try again?')
    if why == EPIC_PUBLISH:
        return (f'The conductor of flow {flow} could not publish the epic and finish the flow. '
                'Stop the flow, or try again?')
    return (f'The epic of flow {flow} has no pull request. Finish the flow with no pull request, '
            'or try again?')


# the problem of a commit with no proof ------------------------------------------------------

def proof_key(entry, url):
    """The key of `WITH_NO_PROOF` for the CI record of a commit whose checks permit no merge."""
    if not url:
        return NO_REQUEST
    causes = (ciwait.OTHER_HEAD, ciwait.NO_NETWORK)  # they say more than the result `unknown`
    return entry['cause'] if entry['cause'] in causes else entry['result']


def write_problem(flow, sid, sha, pr, key, entry, tries, skipped):
    """The problem of the commit sha that has no proof, also for the story `epic`. pr: its request;
    skipped: the work that does not run. For the other parameters, see `conductend.no_proof`."""
    what, action, names = WITH_NO_PROOF[key]
    if key == 'closed' and sid == epicstory.EPIC_ID:  # a publish by hand opens no new one
        action = prhost.REOPEN
    entry = entry or {}
    action = ': '.join(filter(None, (action, pr)))
    if sid in ((flows.load_flow(flow) or {}).get('steps') or {}):  # the story is blocked
        action = f'{action}, then: {flows.requeue_command(flow, sid)}'
    retry.problem(flow, PROOF, sid, sha, what, tries=tries or [entry['t']] if entry else tries,
                  names=[row['name'] for row in entry.get(names) or ()], skipped=skipped,
                  action=action)


def solve_problems(flow, done, by):
    """Each open problem of a missing proof or of a lost network is solved when done(its story) is
    true: the owner can publish and merge a story by hand."""
    for pid, found in retry.problems(flow).items():
        if found['class'] in (PROOF, conductpush.NETWORK) and found['state'] == retry.OPEN \
                and done(found['subject']):
            retry.solved(flow, pid, by)
