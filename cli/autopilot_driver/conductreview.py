"""The design review of the conductor: the start question of an epic, and `design start` after a yes.

`Conductor.step` calls `review` for an epic that passed `design check`, and `start_epic` after the yes.

    review ──► the start question with the full explanation ──► yes ──► start_epic ──► the stories
       ▲              │ the epic changed                         │ no
       │              ▼                                          ▼
       └── design check ◄── the question is cancelled         the stop path

Note: a yes approves one revision of the epic. So a changed epic cancels the open question, and the
driver checks the epic, writes the explanation and asks again. The same way starts when the epic
changed before the question, or after the yes.

Rules:
- `questions.add` writes the explanation from the epic (`qexplain.begin`), so the question, the
  approval and the explanation have one revision.
- `review` finds a question of the same revision first (`find_review`), so a kill before the record
  write asks nothing twice. A kill after the cancel leaves a question with the reason `CHANGED`: this
  is no `no` of the user, so the next pass checks the epic again.
- An answer that came before the cancel counts. A yes to an old revision then fails in `design start`,
  and `start_epic` goes back to the check.
- An epic that nobody can read now cancels nothing: an editor can remove it for a moment.
- The question must ask about the revision that passed the check. A change between the check and the
  question gives another one, so the driver checks the epic again, also after a yes.

Layer: it imports `common`, `conductprompt`, `conductrec`, `decide`, `design`, `designstart`,
`epicexplain`, `flows`, `qsource` and `questions`. Only `conductor` imports it.
"""
import contextlib
import io

from . import (
    common, conductprompt, conductrec, decide, design, designstart, epicexplain, flows, qsource,
    questions)

REJECTED = 'epic rejected'
CHANGED = 'the epic changed: the driver checks it and asks again'  # the reason of the cancel

note = conductprompt.note


def review(conductor, rec):
    """Ask the start question once, with the explanation of the epic, and act on its answer."""
    conductor.leases.claim('design-review')
    flow, rel = conductor.flow, rec['check']['file']
    path = conductor.epic_path(rel)
    blob = qsource.read_source(path)[1]
    qid = rec.get('review_qid') or find_review(flow, blob)
    if qid is None:
        if blob is None:
            return conductor.ask(rec, 'recovery', rec.get('design_session'))
        if rec['check'].get('blob') not in (None, blob):
            return review_again(flow, rel, 'after its check')
        if decide.flow_quiet(flow):  # right before: questions.add reopens a done flow
            return conductor.result('quiet', reason='the flow is quiet')
        qid = questions.add(**epicexplain.design_question(flow, rel))['qid']
    q = conductprompt.find_question(flow, qid)
    if rec.get('review_qid') != qid:
        conductrec.update(flow, review_qid=qid, stage='design-review', step='review', state='waiting')
        note(flow, f'asked the design-review question {qid}', 'the epic passed design check',
             question=qid)
    # `questions.add` reads the epic again, so a change right before it gives a question about a revision
    # that nobody checked
    checked = q is None or rec['check'].get('blob') in (None, q['design_review']['blob'])
    if q is not None and flows.unanswered(q):
        if checked and blob in (None, q['design_review']['blob']) or not questions.cancel(
                flow, CHANGED, qid=qid):  # an answer came first: the next pass reads it
            return None
        return review_again(flow, rel, 'while its start question was open')
    if conductprompt.chosen(q) == 'yes':
        if not checked:  # after the check, `find_review` finds this yes again for the same revision
            return review_again(flow, rel, 'before its start question')
        conductrec.update(flow, step='start', state='running')
        return None
    if (q or {}).get('stale_reason') == CHANGED:  # a kill came after the cancel
        return review_again(flow, rel, 'while its start question was open')
    return conductor.stop(REJECTED)


def find_review(flow, blob):
    """The qid of the start question of this revision of the epic, or None."""
    old = conductrec.superseded(flow)
    return next((q['qid'] for q in flows.flow_questions(flow)
                 if blob and q.get('from') == epicexplain.SENDER
                 and q.get('question') == epicexplain.QUESTION
                 and (q.get('design_review') or {}).get('blob') == blob
                 and q.get('state') not in ('cancelled', 'stale') and q['qid'] not in old), None)


def start_epic(conductor, rec, info):
    """`design start` of the accepted epic (journaled), then the step `stories`."""
    flow, rel, out = conductor.flow, rec['check']['file'], io.StringIO()
    try:
        with contextlib.redirect_stdout(out):  # a restart after its end runs it no more
            if not designstart.finished(flow, rel):
                designstart.start_epic(flow, rel, cwd=info.get('repo'))
    except (SystemExit, flows.FlowError, common.LockTimeout) as exc:
        problem = conductprompt.problem_of(exc, out.getvalue())
        note(flow, 'design start failed', problem)
        if changed_since_review(conductor, rel, info):
            return review_again(flow, rel, 'after its approval')
        return conductor.ask(rec, 'design-start', error=problem)
    conductor.leases.release()  # the design claim; the story stages claim again
    conductrec.update(flow, state='running', stage='stories', step='stories')
    note(flow, 'the conductor ran design start: the stories are ready', 'the user accepted the epic')
    return None


def changed_since_review(conductor, rel, info):
    """True when the epic file differs from the revision that the user accepted: `design start`
    refuses it, and `Try again` would fail the same way."""
    accepted = (info.get('accepted_design') or {}).get('blob')
    blob = qsource.read_source(conductor.epic_path(rel))[1]
    return bool(accepted and blob) and blob != accepted


def review_again(flow, rel, when):
    """The epic changed: check it again and ask the start question for the new revision
    (`find_review` finds none for it). when: the words that say when it changed."""
    conductrec.update(flow, step='check', state='running', review_qid=None,
                      check={'file': rel, 'verdict': None, 'decision': None})
    note(flow, f'the epic {rel} changed {when}',
         'the conductor checks it again and asks the design-review question again')


def check_epic(path):
    """`design check` with each part for the owner; the result has the blob of the epic too."""
    data, blob = qsource.read_source(path)
    return dict(design.check_design(path, data, full=True), blob=blob)
