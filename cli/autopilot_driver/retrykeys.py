"""The keys of `[limits]` in the autopilot config: the steps, the fields, the shipped values, the
ranges and the text of each key.

`retry` reads the config with these tables and gives each name again, so other modules use
`retry.EFFECTIVE`, `retry.SHIPPED` and the others.

This module imports nothing from the package.
"""

STEPS = ('decision', 'fix', 'runner', 'ci', 'no_checks', 'host', 'publish', 'worktree', 'record',
         'plan', 'design', 'run', 'agent', 'agent_exit', 'conductor', 'network', 'login', 'usage',
         'answer', 'final_check')
FIELDS = ('retries', 'retry_delay', 'wait')  # also the three common keys
STORY_STARTS = 'story_decision_starts'  # a budget of all decision starts of one story
TIMES = ('retry_delay', 'wait')  # these fields hold seconds; the others hold a count

HOUR = 3600
DEFAULTS = {'retries': 2, 'retry_delay': 300, 'wait': 1800, STORY_STARTS: 40}
# only where the common value does not fit; a shipped value wins over a common key of the user
SHIPPED = {
    'decision': {'retries': 1, 'wait': HOUR},  # a large merge conflict takes about 40 minutes
    'fix': {'retry_delay': 0},
    'runner': {'retry_delay': 1800},  # a host can have no free runner for almost an hour
    'ci': {'retries': 0, 'wait': 4 * HOUR},
    'no_checks': {'retries': 0, 'wait': 300},
    'host': {'retries': 30, 'retry_delay': 60},
    'run': {'retries': 5},
    'agent': {'wait': 4 * HOUR},
    'agent_exit': {'wait': 600},
    'conductor': {'retries': 5},
    'network': {'retries': 0, 'wait': 24 * HOUR},
    'login': {'retries': 0, 'wait': 24 * HOUR},
    'usage': {'retries': 0, 'wait': 24 * HOUR},
    'answer': {'retries': 0, 'wait': 24 * HOUR},
    'final_check': {'retry_delay': HOUR, 'wait': 14 * 24 * HOUR},
}
FINAL_WAIT = 'final_check_wait'  # the owner can merge weeks later, so it has its own range
# the range and its text of each field, and of each key with its own one
RANGES = {'retries': (0, 50), 'retry_delay': (0, 24 * HOUR), 'wait': (60, 168 * HOUR),
          STORY_STARTS: (1, 200), FINAL_WAIT: (60, 720 * HOUR)}
REASONS = {'retries': 'not a whole number from 0 to 50',
           'retry_delay': 'not a time from 0 to 24h',
           'wait': 'not a time from 1m to 168h',
           STORY_STARTS: 'not a whole number from 1 to 200',
           FINAL_WAIT: 'not a time from 1m to 720h'}
UNKNOWN = 'unknown key'
UNREADABLE = 'the file cannot be read'
# each key of [limits] and the field that says what its value is
KEYS = {STORY_STARTS: STORY_STARTS, **{field: field for field in FIELDS},
        **{f'{step}_{field}': field for step in STEPS for field in FIELDS}}
# the keys that some code reads now. A story that builds a step adds its keys here; `doctor` and
# the config template say that each other key has no effect yet
EFFECTIVE = ('retries', 'retry_delay', 'wait', STORY_STARTS, 'decision_retries',
             'decision_retry_delay', 'decision_wait', 'fix_retries', 'fix_retry_delay',
             'runner_retries', 'runner_retry_delay', 'runner_wait', 'ci_wait', 'no_checks_wait',
             'host_retries', 'host_retry_delay', 'record_retries', 'record_retry_delay',
             'plan_retries', 'design_retries', 'run_retries', 'agent_wait', 'agent_exit_wait',
             'conductor_retries', 'conductor_retry_delay', 'network_wait', 'login_wait',
             'usage_wait', 'publish_retries', 'publish_retry_delay', 'worktree_retries',
             'worktree_retry_delay', 'answer_wait', FINAL_WAIT, 'final_check_retry_delay')
# the keys that the config template shows, each with its reason. A step with no row here has no
# value of its own: it uses the common keys
ABOUT = {
    'retries': 'new tries after the first try, for a step with no value of its own',
    'retry_delay': 'time between two tries',
    'wait': 'longest time of one try',
    STORY_STARTS: 'all decision starts of one story, because each start costs money',
    'decision_retries': 'new starts of the decision model for one event',
    'decision_retry_delay': 'time before a new start of the decision model',
    'decision_wait': 'longest time of one start of the decision or report model; applies at the next start',
    'fix_retries': 'new attempts to correct failed checks or a conflict',
    'fix_retry_delay': 'time before the next attempt; 0s: it starts at once',
    'runner_retries': 'new starts of a CI job that got no runner or was cancelled',
    'runner_retry_delay': 'time before a new start of such a CI job',
    'runner_wait': 'longest time that a CI job waits for a runner in one try',
    'ci_retries': 'no second wait for the checks of one commit',
    'ci_wait': 'longest time until all checks of one commit end, with the runner tries in it',
    'no_checks_retries': 'no second wait for the first check',
    'no_checks_wait': 'longest time until the first check of a commit starts',
    'host_retries': 'CI reads from the host that can fail in a row',
    'host_retry_delay': 'time between two reads after an error of the host',
    'record_retries': 'new tries to read a lost decision record, and for each wait of its recovery',
    'record_retry_delay': 'time between two tries to read a lost decision record',
    'publish_retries': 'new tries of a push or pull request after a temporary server error',
    'publish_retry_delay': 'time between two tries of a publish',
    'worktree_retries': 'new looks at an epic worktree with changes that are not committed',
    'worktree_retry_delay': 'time between two looks at such a worktree',
    'plan_retries': 'restarts of one plan session; the flag --max-restarts wins',
    'design_retries': 'restarts of one design session; the flag --max-restarts wins',
    'run_retries': 'restarts of one run session, which is long; the flag --max-restarts wins',
    'agent_wait': 'longest time of an agent process with no sign of work',
    'agent_exit_wait': 'longest time of an agent process after the end of its session',
    'conductor_retries': 'new starts of a conductor that makes no progress, and new tries of the end '
                         'pass after them',
    'conductor_retry_delay': 'time between two tries of the end pass of such a flow',
    'network_retries': 'no second wait for a lost network',
    'network_wait': 'longest wait for a lost network',
    'login_retries': 'no second wait for an expired login',
    'login_wait': 'longest wait for an expired login',
    'usage_retries': 'no second wait for a usage limit',
    'usage_wait': 'longest wait for a usage limit',
    'answer_retries': 'no second wait for an answer',
    'answer_wait': 'longest wait for an answer to a question of a flow, from the time of the question',
    FINAL_WAIT: 'how long the driver looks often for the merge of the final request of a done flow; '
                'then once a day',
    'final_check_retry_delay': 'time between two such looks',
}
