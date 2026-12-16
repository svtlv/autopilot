"""The fake `gh` and `glab` of the end-stage tests, a helper that no test file runs.

`FAKE_CHECKS` is the source of a program that logs its call and prints the answer file. An answer
that is a JSON object with a `state` and no merge state gets a clean one, as a host with no conflict
answers. `run_check` makes one check run, as `gh` prints it. `answer` makes the whole answer, with
the merge state that the host says: `clean`, `conflict` or `unknown`.
"""
import json

# what GitHub says in `mergeable` and `mergeStateStatus` for each merge state of `ciwait.merge_state`
MERGE_FIELDS = {'clean': ('MERGEABLE', 'CLEAN'), 'conflict': ('CONFLICTING', 'DIRTY'),
                'unknown': ('UNKNOWN', 'UNKNOWN')}


# a gh or glab that logs its call and prints the answer file; `error` makes it fail
FAKE_CHECKS = '''\
import json, os, sys
from pathlib import Path
with open(os.environ['FAKE_CI_CALLS'], 'a') as f:
    f.write(json.dumps([Path(sys.argv[0]).stem] + sys.argv[1:]) + '\\n')
answer = Path(os.environ['FAKE_CI_ANSWER']).read_text()
if answer == 'error':
    print('HTTP 401: bad token secret-token', file=sys.stderr)
    sys.exit(1)
try:
    found = json.loads(answer)
except ValueError:
    found = None
if isinstance(found, dict) and 'state' in found and 'mergeable' not in found:
    found.update(mergeable='MERGEABLE', mergeStateStatus='CLEAN')
    answer = json.dumps(found)
print(answer)
'''


def run_check(conclusion='', status='COMPLETED'):
    """A check run of statusCheckRollup, as gh prints it."""
    return {'__typename': 'CheckRun', 'name': 'secret-check-name', 'status': status,
            'conclusion': conclusion}


def answer(*rows, state='OPEN', merge='clean', head=None):
    """The JSON answer of `gh pr view`: the check runs and the merge state that the host says."""
    mergeable, status = MERGE_FIELDS[merge]
    found = {'state': state, 'statusCheckRollup': list(rows), 'mergeable': mergeable,
             'mergeStateStatus': status}
    if head:  # the commit that the host shows as the head of the request
        found['headRefOid'] = head
    return json.dumps(found)
