"""The draft state and the marked part of the final request of a flow (Story 8 of the retry epic).

The end of a flow calls `apply` with the problems that stay open, before it closes the flow:

    a problem is open ──► the marked part at the top of the text ──► a draft
    no problem, and the driver marked the request before ──► ready ──► the marked part goes

Note: each line runs from left to right. The part goes last, so a kill in the middle leaves the mark
that the next pass needs. A try after a kill reads the request first and does only what is left.

The marked part stands between START and END. It says `Do not merge yet` and lists each open problem:
the story or the check, the reason, the tries, the stories that wait for it and the action of the
owner.

The field `final` of flow.json is {'url', 'state'}. It comes before the first write on the host:

    None        the writes began
    draft       the request is a draft, because a problem is open
    no-drafts   the host or the tool has no draft requests: a normal request with the marked part
    ready       a person marked the draft ready

Rules:
- The driver writes only the marked part. Each other word of the text stays.
- A merged or closed request stays as it is. So does a request that a person marked ready, while a
  problem is open.
- A request that must stay a draft with no problem too (the user or the run asked for it) loses the
  marked part only.
- Each try follows the retry rule of a publish (`publishretry`), with its own cause for each end of the
  flow. After the last try its problem stays open, and the flow ends all the same. This problem says
  nothing about the work, so it never makes a draft (`flowdone.about_request`).
- The text of a problem is data. It goes into a code span: the host then makes no mention, no link and
  no closed issue of it. `retry.clean` cuts it and removes each secret.
- The request holds no local data. `private` writes `<local path>` in place of each absolute path of
  this computer. The problem of a dirty epic worktree shows fixed words and the number of files
  only. The local record and the report keep the full values.
- A flow that is stopping or stopped writes nothing.

Layer: it imports `common`, `conductpr`, `conductprompt`, `conductpush`, `conductrec`, `epicstory`,
`flowdone`, `flows`, `gitlock`, `prhost`, `publishretry`, `retry`, `simplestory` and `steps`.
`flowend` and `conductepic` import it.
"""
import functools
import os
from pathlib import Path
import re
import time

from . import (
    common, conductpr, conductprompt, conductpush, conductrec, epicstory, flowdone, flows,
    gitlock, prhost, publishretry, retry, simplestory, steps)

START, END = '<!-- autopilot:problems -->', '<!-- /autopilot:problems -->'
# the part with the empty line after it. A person who edits the text can change the line ends
PART_RE = re.compile(f'{re.escape(START)}.*?{re.escape(END)}(?:\r?\n){{0,2}}', re.DOTALL)
WARNING = 'Do not merge yet'
MORE = 'More open problems: {}. See the decision log of the flow.'
NAMES = 5  # the names of checks or files that one problem shows
FIELD = flowdone.FINAL  # the field of flow.json
DRAFT, NO_DRAFTS, READY = flowdone.DRAFT, flowdone.NO_DRAFTS, flowdone.READY  # its `state`
WHAT = 'draft state and the list of problems of the final pull request'
LOCAL = '<local path>'  # in place of a folder or a file of this computer
WORKTREE = 'worktree'  # the class of the problem of a dirty epic worktree (`epicdirty.STEP`)
# the fixed actions of that problem: its own one names the worktree
COMMIT = 'commit or remove the files in the epic worktree (the report of the flow lists them)'
UNREAD = 'make git status work in the epic worktree (the report of the flow says where it is)'
# the starts of an absolute path that need no second `/`: `~/`, `C:\` and `\\server`
ROOTED = r'~[\\/]|[A-Za-z]:[\\/]|\\\\'
# a path can stick to a one letter option, such as `-I/opt/inc` or `git -C/work`
OPTION = r'(?<=(?<![\w\-])-[A-Za-z])'
# a quoted path can hold spaces
QUOTED_RE = re.compile(rf'([\'"`])(?:/[^/\n\'"`]+/|{ROOTED})[^\n]*?\1')
FILE_RE = re.compile(r'(?<=file://)[^\s\'"`]+')  # a `file:` URL names a folder of this computer
# another path ends at a space or a quote. A URL and a relative path have a name before their first
# `/`, and the `//` of `://` starts no path. A `>` after a name ends a placeholder (`<flow>/x`), and
# a `>` after a number or a space is a redirect
PATH_RE = re.compile(
    rf'(?:(?<![\w.\-~/\\<}}\]])(?<![A-Za-z_]>)|{OPTION})'
    rf'(?:(?!(?<=:)//)//?[^\s/\'"`]+/|{ROOTED})[^\s\'"`]*')


# the local data ----------------------------------------------------------------------------------

def local_roots(info):
    """A pattern for each folder of this computer that a text of a problem can name, the longest
    first: the state folder, the home folder, the repository and each worktree of the flow. It
    also finds a folder with a space in its name."""
    found = [common.state_root(), Path.home(), info.get('repo'),
             (info.get('epic') or {}).get('worktree'), (info.get('run') or {}).get('path'),
             *(step.get('worktree') for step in (info.get('steps') or {}).values())]
    forms = {form.rstrip('\\/') for root in found if root
             for form in (str(root), os.path.realpath(root))}
    return [re.compile(rf'(?:(?<![\w.\-])|{OPTION})' + r'[\\/]+'.join(map(re.escape, re.split(r'[\\/]+', form)))
                       + r'(?![\w\-])[^\s\'"`]*', re.IGNORECASE if common.WINDOWS else 0)
            for form in sorted(forms, key=len, reverse=True)
            if re.search(r'[\\/]', form)]  # never the root of the file system


def hidden(match):
    """LOCAL for one path; the punctuation after it stays."""
    found = match[0]
    return LOCAL + found[len(found.rstrip('.,:;)]}>')):]


def private(text, roots):
    """text with LOCAL in place of each absolute path of this computer. A URL and a relative path
    stay. roots: `local_roots`."""
    text = QUOTED_RE.sub(rf'\1{LOCAL}\1', str(text))
    for pattern in (*roots, FILE_RE, PATH_RE):
        text = pattern.sub(hidden, text)
    return text


# the marked part ---------------------------------------------------------------------------------

def code(text, limit=retry.NAME_CHARS):
    """A text of the driver, the runner or the host as a code span, which holds no mark of a part."""
    return '`' + retry.clean(text, limit).replace('`', "'").replace('<!--', '<! --') + '`'


def subject_name(subject):
    """The subject of a problem for the reader: `story 3`, `the flow`, `the epic`."""
    if subject == conductrec.DESIGN:
        return simplestory.name_of(None)
    return 'the flow' if subject == 'flow' else simplestory.name_of(subject)


def waiting(info, sid):
    """The ids of the stories that wait for the story sid, directly or through other stories."""
    steps = info.get('steps') or {}
    return [other for other in flows.dependents(flows.step_list(info), sid)
            if steps[other].get('state') != 'done'] if sid in steps else []


def row(info, found, roots):
    """One open problem as a list item of the part, with no local data (`private`)."""
    def span(text, limit=retry.NAME_CHARS):
        return code(private(text, roots), limit)

    # the names in the problem of a story are the stories that wait for it: they have their own
    # line. The names of a dirty worktree are local files: only their number goes into the request
    names = [] if found['class'] in (conductrec.STORY, WORKTREE) else found['names']
    shown = ', '.join(map(span, names[:NAMES]))
    more = f' and {len(names) - NAMES} more' if len(names) > NAMES else ''
    action, files = found['action'], found.get('dirty_files')
    if found['class'] == WORKTREE:
        action = UNREAD if files == 0 else COMMIT  # 0: `git status` failed
        shown = f'files: {files}' if files else ''
    tries = [t for t in found['tries'] if t]
    last = time.strftime(', the last one at %Y-%m-%d %H:%M UTC', time.gmtime(tries[-1])) \
        if tries else ''
    held = ', '.join(f'story {sid}' for sid in waiting(info, found['subject']))
    return '\n'.join([
        f"- **{subject_name(found['subject'])}**: {span(found['what'])}"
        + (f' ({shown}{more})' if shown else ''),
        f"  - Tries: {found['count'] or 'none'}{last}",
        *([f'  - Waits for it: {held}'] if held else []),
        *([f"  - What to do: {span(action, retry.ACTION_CHARS)}"] if action else [])])


def part(info, problems):
    """The marked part for these open problems of the flow, of at most `conductpr.LIMIT` characters."""
    head = [START, f"**{WARNING}.** The Autopilot flow {info['flow']} ended with open problems. "
                   'In a command, `AP` is the `autopilot` program.', '']
    roots = local_roots(info)
    rows = [row(info, found, roots) for found in problems]
    return conductpr.fitted(head, rows, MORE, END).rstrip('\n')


def without_part(text):
    return PART_RE.sub('', text)


def with_part(text, marked):
    """The text with the marked part at its top, in place of an older one."""
    return f'{marked}\n\n{without_part(text)}'


def same(one, other):
    """True for two equal texts. The host can change the line ends and the empty lines at the end."""
    return one.replace('\r\n', '\n').rstrip() == other.replace('\r\n', '\n').rstrip()


# the writes on the host --------------------------------------------------------------------------

def save(flow, url, state):
    """Set the field `final` of flow.json; no write when it is the same."""
    new = {'url': url, 'state': state}
    if (flows.load_flow(flow) or {}).get(FIELD) != new:
        with flows.edit_flow(flow) as info:
            info[FIELD] = new


def mark(flow, folder, host, item, info, problems):
    """Problems are open: the marked part, then the draft state. None, or why one of them failed."""
    url, saved = item['url'], info.get(FIELD) or {}
    if saved.get('url') == url and saved.get('state') in (DRAFT, READY) and not item['draft']:
        return save(flow, url, READY)  # the decision of a person
    text = with_part(item['text'], part(info, problems))
    failed = [None if same(text, item['text']) else prhost.set_text(folder, url, text)]
    common.crash_point('finalpr.text')
    why = None if item['draft'] else prhost.set_draft(folder, host, url, True)
    common.crash_point('finalpr.draft')
    if why is None or prhost.no_drafts(why):
        save(flow, url, NO_DRAFTS if why else DRAFT)
    else:
        failed.append(why)
    failed = [found for found in failed if found]
    # an error that can end with time comes first: it gives both writes a new try
    return min(failed, key=lambda found: not prhost.temporary(found), default=None)


def clear(flow, folder, host, item, info, keep_draft):
    """No problem is open: the request is ready, then the marked part goes. None, or why not."""
    url, text = item['url'], without_part(item['text'])
    ours = (info.get(FIELD) or {}).get('url') == url or text != item['text']
    why = None
    if ours and item['draft'] and not keep_draft:
        save(flow, url, None)  # else `mark` of a later end takes this write for the one of a person
        why = prhost.set_draft(folder, host, url, False)
    common.crash_point('finalpr.ready')
    if why is None and text != item['text']:
        why = prhost.set_text(folder, url, text)
    common.crash_point('finalpr.cleared')
    if why is None:
        with flows.edit_flow(flow) as fresh:
            fresh.pop(FIELD, None)
            if not item['draft'] or ours and not keep_draft:  # the request is ready now
                (fresh.get('publish') or {}).pop('stayed_draft', None)
    return why


def write(flow, url, problems, keep_draft):
    """One try, for `publishretry.attempt`: (None, None), or (None, the problem)."""
    try:
        with gitlock.git_lock(flow):  # `flow stop` ends only when no command holds it
            info = flows.require_flow(flow)
            if info.get('state') in flows.HELD_STATES:
                return None, f"the flow is {info['state']}: no remote write"
            why = steps.owner_problem(info)
            if why:
                return None, why
            if problems and (info.get(FIELD) or {}).get('url') != url:
                save(flow, url, None)  # before the read: a later end then cleans up after a failure
            host, why = prhost.pr_tool(info['repo'], url)
            if why:
                return None, why
            item = dict(prhost.request_at(info['repo'], host, url), url=url)
            if item['state'] != 'open':
                return None, None
            return None, mark(flow, info['repo'], host, item, info, problems) if problems \
                else clear(flow, info['repo'], host, item, info, keep_draft)
    except (prhost.PrLookupError, common.LockTimeout, flows.FlowError) as exc:
        return None, str(exc)


def by_hand(url, problems):
    """The action of the owner when no try is left."""
    return f'make {url} a draft until its problems are solved' if problems \
        else f'mark {url} ready, and remove its part `{WARNING}`'


def apply(flow, url, problems, keep_draft=False):
    """Write the draft state and the marked part of the final request at url. problems: the problem
    notes that are open at the end of the flow (`flowdone.open_problems`). keep_draft: the request
    stays a draft with no problem too.

    True when that ended, also with no try left: its problem stays open. False: a later pass tries it
    again. With no problem and no field `final`, the driver never marked a request: no call."""
    info = flows.load_flow(flow) or {}
    problems = [found for found in problems if not flowdone.about_request(found)]
    if not problems and not info.get(FIELD):
        return True
    subject = simplestory.SIMPLE_ID if simplestory.is_simple(info) else epicstory.EPIC_ID
    action = by_hand(url, problems)
    got = publishretry.attempt(
        flow, subject, f"{flowdone.REQUEST}{info.get('ends') or 0}",
        functools.partial(write, flow, url, problems, keep_draft),
        lambda problem: conductpush.no_network(
            flow, conductpush.epic_remote(flow), info.get('base_branch'), 'publish', WHAT, problem,
            subject, action),
        f'the {WHAT}', own_only=True, action=action,
        what=f'the driver could not write the {WHAT}', quiet=flows.HELD_STATES)
    if got.kind == publishretry.WAIT:
        return False
    if got.kind == publishretry.DONE:
        conductpush.went_through(flow, subject)
        for pid, found in retry.problems(flow).items():  # also the one of an earlier end
            if found['state'] == retry.OPEN and flowdone.about_request(found):
                retry.solved(flow, pid, 'a later write ended')
    else:
        conductprompt.note(flow, f'the conductor could not write the {WHAT}', got.problem)
    return True
