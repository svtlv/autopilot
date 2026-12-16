"""The fake `gh` and `glab` of the end-stage tests, a helper that no test file runs.

`FAKE_CHECKS` is the source of a program that logs its call and prints the answer file.
`run_check` makes one check run, as `gh` prints it.
"""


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
print(answer)
'''


def run_check(conclusion='', status='COMPLETED'):
    """A check run of statusCheckRollup, as gh prints it."""
    return {'__typename': 'CheckRun', 'name': 'secret-check-name', 'status': status,
            'conclusion': conclusion}
