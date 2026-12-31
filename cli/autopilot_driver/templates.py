"""Config templates, config states and the config-init and install-wrapper commands."""
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path

from . import common, configfile, resources, retry, toolcheck
from .common import CLI_NAMES, command_kwargs, die, emit, ROUTER, state_root
from .ini import (config_lines, HEADER_RE, LINE_BREAK, LOCK_HELD_ENV, config_lock, in_repository,
                  ini_set, is_private, key_as_read, lock_repo, ralphex_items, read_config, redact)
from .timing import fmt_duration, MAX_ACTIVE, POLICY


def comment_out_values(text):
    """Comment every active key so a local copy overrides nothing until set."""
    out = []
    for line in text.splitlines():
        stripped = line.strip()
        active = stripped and stripped[0] not in '#;' and '=' in stripped \
            and not HEADER_RE.match(stripped)
        out.append(f'# {line}' if active else line)
    return '\n'.join(out) + '\n'


CONFIG_DEST = {'ralphex': '.ralphex/config', 'agrouter': '.agrouter/config',
               'autopilot': '.autopilot/config'}
# a line each tool's template starts with: a file without it was written by hand (partial)
TEMPLATE_MARK = {'ralphex': '# ralphex configuration', 'agrouter': '# agrouter embedded defaults',
                 'autopilot': '# autopilot repository config'}


def config_state(path, tool):
    """missing, partial (hand-written, no template) or full (made from the tool's template)."""
    path = Path(path)
    if not path.exists():
        return 'missing'
    try:  # the bounded reader: a link to a pipe or a device never blocks, and is no template
        head = read_config(path).splitlines()[:5]
    except (OSError, ValueError):
        return 'partial'
    return 'full' if any(l.strip().startswith(TEMPLATE_MARK[tool]) for l in head) else 'partial'


def ralphex_with_comments(text):
    """active_with_comments as ralphex reads its config: `key: value`, quotes and a [DEFAULT]
    section (the keys of it are top keys) count. The comment is the # lines right above."""
    lines = config_lines(text)
    out = []
    for start, _, section, key, value in ralphex_items(text):
        if key is None:
            continue
        notes = []
        for above in reversed(lines[:start]):
            if not above.strip() or above.strip()[0] not in '#;':
                break
            notes.append(above.strip().lstrip('#;').strip())
        out.append((section, key, value, '\n'.join(reversed(notes)) or None))
    return out


def active_with_comments(text, tool=None):
    """[(section, key, value, comment)] for active keys; comment = the # lines right above."""
    if tool == 'ralphex':
        return ralphex_with_comments(text)
    out, section, notes = [], None, []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            notes = []
            continue
        if line[0] in '#;':
            notes.append(line.lstrip('#;').strip())
            continue
        m = HEADER_RE.match(line)
        if m:
            section, notes = m.group(2).strip(), []
            continue
        if '=' in line:
            key, value = line.split('=', 1)
            out.append((section, key.strip(), value.strip(), '\n'.join(notes) or None))
        notes = []
    return out


class TemplateError(Exception):
    """A tool gave no config template; the text says why."""


def safe_host():
    """The machine of the lookup of a template program (the PATH of this process)."""
    env = dict(os.environ)
    endings = tuple(e for e in env.get('PATHEXT', '').split(';') if e)
    return toolcheck.Host(system=sys.platform, folders=env.get('PATH', '').split(os.pathsep),
                          env=env, home=str(Path.home()), cwd=os.getcwd(), repo=common.git_root(),
                          pathext=endings or toolcheck.PATHEXT)


def safe_runner(host):
    """The plan runner that a template run may start: AUTOPILOT_CLI first, else ralphex.windows or
    ralphex. A file of the repository (or a link into it) never counts. None without one."""
    override = host.env.get('AUTOPILOT_CLI')
    names = CLI_NAMES
    if override:
        folder, name = os.path.split(override)
        if folder:  # the runner starts in the repository root
            host = replace(host, folders=[os.path.abspath(
                os.path.join(host.repo or host.cwd, folder))])
        names = (name,)
    return next(filter(None, (toolcheck.lookup(name, host)[0] for name in names)), None)


def read_runner_template(program, env=None):
    """The runner's embedded default config, as `--dump-defaults` writes it.

    program and env: the runner and the environment of the caller, else those of this process.
    """
    tmp = state_root() / f'dump-{secrets.token_hex(4)}'
    try:
        code, out = common.run_quiet([program, '--dump-defaults', str(tmp)], timeout=60, env=env)
        src = tmp / 'config'
        if code != 0 or not src.exists():
            raise TemplateError(f'--dump-defaults failed: {out[-300:]}')
        return src.read_text(encoding='utf-8')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def runner_template():
    """read_runner_template for a command: an error ends it."""
    host = safe_host()
    cli = safe_runner(host)
    if not cli:
        die(f'not installed: ralphex.windows; {common.SETUP_HINT}')
    try:
        return read_runner_template(cli, toolcheck.child_env(host))
    except TemplateError as exc:
        die(str(exc))


def read_router_template(program=ROUTER, env=None):
    """The router's commented embedded defaults, as it writes them for a new global config.

    agrouter installs that template on its first run into an empty AGROUTER_CONFIG_DIR. Run it
    there, from an empty directory and with no key, so it reads no user config, sends no
    classifier request (it fails with classifier_no_key) and never touches the real global file.
    program and env: the router and the environment of the caller, else those of this process.
    """
    tmp = state_root() / f'router-{secrets.token_hex(4)}'
    (tmp / 'cwd').mkdir(parents=True)
    env = {k: v for k, v in (os.environ if env is None else env).items()
           if k != 'AGROUTER_CLASSIFIER_API_KEY'}
    env['AGROUTER_CONFIG_DIR'] = str(tmp / 'global')
    try:
        try:
            res = subprocess.run(**command_kwargs([program, '--api-key=', '-p', 'template']),
                                 capture_output=True, text=True, encoding='utf-8',
                                 errors='replace', timeout=60, cwd=tmp / 'cwd', env=env,
                                 stdin=subprocess.DEVNULL)
            out = (res.stdout + res.stderr).strip()
        except (OSError, subprocess.SubprocessError) as exc:
            out = str(exc)
        src = tmp / 'global' / 'config'
        if not src.exists():
            raise TemplateError(
                f'agrouter wrote no config template (upgrade agrouter): {out[-300:]}')
        text = src.read_text(encoding='utf-8')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    # a template holds no secret; clear any key value anyway before it reaches a repository
    return re.sub(r'(?m)^(\s*[#;]?\s*api_key\s*=).*$', r'\1', text)


def router_template():
    """read_router_template for a command: an error ends it."""
    host = safe_host()
    router = toolcheck.lookup(ROUTER, host)[0]  # the file of the safe lookup, never of the repository
    if not router:
        die(f'not installed: agrouter; {common.SETUP_HINT}')
    try:
        return read_router_template(router, toolcheck.child_env(host))
    except TemplateError as exc:
        die(str(exc))


def autopilot_template():
    lines = ['# autopilot repository config: committed, shared by everyone who runs autopilot here.',
             '# Layering: built-in defaults < ~/.config/autopilot/config (AUTOPILOT_CONFIG)',
             '# < this file < AUTOPILOT_TIMEOUTS. Comments must be on their own lines.',
             '# Autopilot reads four sections: [timeouts], [decision], [epic] and [limits]. Names,',
             '# updates and wake are fixed. The user file (AUTOPILOT_CONFIG) can also have the section',
             '# [bus] with the key dir: an absolute folder for the message bus of this computer.',
             '# Autopilot ignores this key in a repository file.',
             '', '[timeouts]',
             '# Response time per decision: 90s, 10m, 1h, 1h30m or never. After it the',
             '# recommended answer is taken and logged. <key>.remind sets a reminder before it.']
    for key, (timeout, remind, about) in POLICY.items():
        lines.append(f'# {key}: {about}')
        lines.append(f'# {key} = {fmt_duration(timeout)}')
        if remind:
            lines.append(f'# {key}.remind = {fmt_duration(remind)}')
    lines += ['', '[decision]',
              '# The model of a decision model (a failed run, a question of the plan runner, a change',
              '# request) in a repository with no router. Value: model[:effort]. One key for each',
              '# host: the key of the host that launches the decision is used. A repository with a',
              '# router ignores this section: the router chooses. The report model of the final report',
              '# reads claude_model too.',
              '# claude_model = opus:medium',
              '# codex_model = gpt-6.2-sol:medium']
    lines += ['', '[epic]',
              '# The number of stories of one epic that plan, run or merge at the same time: a',
              '# whole number of 1 or more. More stories use the limit of the account faster.',
              f'# max_active_stories = {MAX_ACTIVE}']
    lines += ['', *limits_template()]
    return '\n'.join(lines) + '\n'


def limits_template():
    """The lines of [limits] in the autopilot template: each key of `retry.ABOUT`, commented
    out, with its reason and its value with no config."""
    lines = ['[limits]',
             '# How often autopilot tries a step again, and how long one try can take.',
             '# A step can have its own <step>_retries, <step>_retry_delay and <step>_wait.',
             '# Order: the step key, the shipped value of the step, the common key, the default.',
             '# The repository file wins over the user file. Times: 90s, 10m, 1h or 1h30m.',
             '# The steps:',
             *(f"#   {', '.join(retry.STEPS[i:i + 8])}" for i in range(0, len(retry.STEPS), 8)),
             '']
    for key, about in retry.ABOUT.items():
        later = '' if key in retry.EFFECTIVE else ' (no effect yet)'
        number, _source = retry.value_of({}, key)
        lines += [f'# {key}: {about}{later}', f'# {key} = {retry.show(key, number)}']
    return lines


# a key line of a template, active or commented out. A prose line is not one: its first word is
# not followed by `=`, and a key starts with a small letter (unlike an environment variable)
TEMPLATE_KEY = re.compile(r'^(?:[#;]\s*)?([a-z][A-Za-z0-9_.-]*)\s*=(.*)$')


def parse_template(text):
    """{section: {'text': str, 'keys': {key: {'value': str, 'text': str}}}} of a template.

    '' is the section of the top keys. value is the built-in value. The text of a key is the
    comment block directly above it. Every other comment is text of a section: of the next
    header, or of the current section when a key comes first. A template can repeat a key as an
    example: the first line gives the value, and from the first repeated key to the next header
    each line is only text of the current section.
    """
    sections, name, example = {}, '', False
    notes, blocks = [], []  # the comment block that runs now; the ones a blank line ended

    def section(title):
        return sections.setdefault(title, {'text': [], 'keys': {}})

    for line in config_lines(text):
        line = line.strip()
        header = HEADER_RE.match(line)
        if header:
            name, example = header.group(2).strip(), False
            section(name)['text'] += blocks + notes
            notes, blocks = [], []
            continue
        match = None if example else TEMPLATE_KEY.match(line)
        if match:
            keys = section(name)['keys']
            key = match.group(1)
            section(name)['text'] += blocks
            blocks = []
            if key not in keys:
                keys[key] = {'value': redact(key, match.group(2).strip()),
                             'text': '\n'.join(notes)}
                notes = []
                continue
            example = True
        if line:
            notes.append(re.sub(r'^[#;] ?', '', line))
        elif example:
            section(name)['text'] += notes
            notes = []
        else:
            blocks += notes
            notes = []
    if blocks or notes:
        section(name)['text'] += blocks + notes
    return {title: {'text': '\n'.join(found['text']), 'keys': found['keys']}
            for title, found in sections.items()}


# sections autopilot no longer reads: the pipeline hardcodes them; only [timeouts], [decision],
# [epic] and [limits] are read
OBSOLETE_SECTIONS = ('review', 'publish', 'updates', 'wake', 'compact', 'worktree')


def cmd_config_init(args):
    """Write a tool's full commented default config into the repository (nothing active yet).

    --merge upgrades a partial (hand-written) file: the template is written and every active
    key of the old file is set again in it, with the comment lines that stood above it. It
    refuses a repository file that holds a secret or a notify_* key.
    """
    dest = Path(args.dest or CONFIG_DEST[args.tool])
    repo = lock_repo(dest)
    # a file inside the repository changes under config_lock, like config-set and set-docs
    if repo and not os.environ.get(LOCK_HELD_ENV):
        try:
            with config_lock(repo):
                return write_config_init(args, dest)
        except common.LockTimeout as exc:
            die(str(exc))
    return write_config_init(args, dest)


class ConfigRefused(Exception):
    """write_config_file refused a write; the text says why and holds no secret value."""


def merged_items(dest, tool, state=None):
    """The active keys of a partial file that a merge keeps: [(section, key, value, comment)]."""
    if (state or config_state(dest, tool)) != 'partial':
        return []
    try:
        text = read_config(dest)
    except (OSError, ValueError) as error:  # a pipe, a device, a large or a binary file
        raise ConfigRefused(f'refusing to merge {dest}: it cannot be read as a config file: '
                            f'{error}') from error
    return [item for item in active_with_comments(text, tool)
            if not (tool == 'autopilot' and item[0] in OBSOLETE_SECTIONS)]


def merge_refusal(dest, kept):
    """The text that says why a merge of `kept` into `dest` is refused, or None: a repository
    file that holds a secret or a notify_* key is committed, so the merge never writes it."""
    private = [f'[{sec}] {key_as_read(k)}' if sec else key_as_read(k)
               for sec, k, value, _ in kept if is_private(k, value)]
    if private and in_repository(dest):
        return (f'refusing to merge {dest}: it holds {", ".join(private)}, and repository '
                'configs are committed; move each of these lines to the global config, then '
                'run the same command again')
    return None


def merge_would_refuse(dest, tool):
    """The refusal text that `write_config_file(dest, tool, merge=True)` would give, else None.
    It writes nothing, so a caller can check every file before the first write."""
    try:
        return merge_refusal(dest, merged_items(dest, tool))
    except ConfigRefused as error:
        return str(error)


def write_config_file(dest, tool, merge=False, force=False):
    """Write the full commented template of `tool` to `dest`; return the result as a dict.

    A file that exists is left alone unless `force`, or `merge` on a partial (hand-written)
    file. A merge keeps every active key of the old file (with the comment lines above it),
    saves the old file in `state_root()/config-backups` and refuses (ConfigRefused) a repository
    file that holds a secret or a notify_* key. The caller holds config_lock when needed.
    """
    state = config_state(dest, tool)
    if state != 'missing' and not force and not (merge and state == 'partial'):
        return {'ok': True, 'tool': tool, 'file': str(dest), 'created': False, 'state': state}
    kept = merged_items(dest, tool, state) if merge else []
    refusal = merge_refusal(dest, kept)
    if refusal:
        raise ConfigRefused(refusal)
    text = comment_out_values({'ralphex': runner_template, 'agrouter': router_template,
                               'autopilot': autopilot_template}[tool]())
    for section, key, value, comment in kept:
        text = ini_set(text, key, value, section, comment)
    if kept:
        # outside the repository, so the old file is never committed by accident
        backup = state_root() / 'config-backups' / \
            f'{dest.parent.name}-{dest.name}-{time.strftime("%Y%m%d-%H%M%S")}'
        # the old file can hold a secret: only the owner reads the backups
        configfile.make_private_folder(backup.parent)
        if not common.WINDOWS:
            os.chmod(backup.parent, 0o700)  # an older version made it with the default mode
        configfile.write_atomic(backup, dest.read_bytes(), private=True)
    dest.parent.mkdir(parents=True, exist_ok=True)
    configfile.write_atomic(dest, text)
    return {'ok': True, 'tool': tool, 'file': str(dest), 'created': True, 'state': 'full',
            'merged': [f'[{sec}] {key_as_read(k)}' if sec else key_as_read(k)
                       for sec, k, _, _ in kept],
            'backup': str(backup) if kept else None}


def write_config_init(args, dest):
    try:
        emit(write_config_file(dest, args.tool, args.merge, args.force))
    except ConfigRefused as exc:
        die(str(exc))


def sh_literal(value):
    """A POSIX shell word that is exactly value: always single-quoted."""
    return "'" + value.replace("'", "'\\''") + "'"


def cmd_install_wrapper(args):
    """Install the Codex-through-router wrapper into .ralphex/scripts/.

    A direct call holds config_lock, so it cannot run while set-docs or upgrade-wrapper may
    put the wrapper files back. Those two hold the lock themselves and set LOCK_HELD_ENV.
    """
    repo = common.git_root()
    if repo and not os.environ.get(LOCK_HELD_ENV):
        try:
            with config_lock(repo):
                return write_wrapper(args)
        except common.LockTimeout as exc:
            die(str(exc))
    return write_wrapper(args)


class WrapperRefused(Exception):
    """install_wrapper_at refused a write; the text says why."""


def wrapper_names(windows):
    """The wrapper files below `.ralphex/scripts`: the .cmd and .py pair on Windows, else .sh."""
    return ['codex-agrouter.cmd', 'codex-agrouter.py'] if windows or common.WINDOWS \
        else ['codex-agrouter.sh']


def install_wrapper_at(repo, docs, doc_dirs, windows=False, force=False, missing_only=False):
    """Write the Codex wrapper below `repo/.ralphex/scripts` (never below the current folder).

    Return `{ok, files, written, codex_command}` with paths relative to `repo`: `files` holds
    every wrapper file, `written` those that this call wrote. A wrapper file that exists is a
    refusal (WrapperRefused) unless `force`. missing_only writes only the files that are missing
    and keeps the others (a retry after a partial install). The caller holds config_lock.
    """
    for name in list(docs) + list(doc_dirs):
        if LINE_BREAK.search(name):
            raise WrapperRefused(f'a name with a line break is not allowed: {name!r}')
    dest_dir = Path(repo) / '.ralphex/scripts'
    names = wrapper_names(windows)
    for name in names:
        dest = dest_dir / name
        if dest.exists() and not force and not missing_only:
            raise WrapperRefused(f'{dest} exists; pass --force to replace it')
    dest_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for name in names:
        if missing_only and (dest_dir / name).exists():
            continue
        text = resources.asset(name).read_text(encoding='utf-8')
        if name.endswith('.sh'):
            # single quotes: bash expands nothing inside, so "$" or "`" in a file name stays literal
            text = text.replace('__DOCS__', '\n'.join(f'  {sh_literal(d)}' for d in docs)) \
                       .replace('__DOC_DIRS__', '\n'.join(f'  {sh_literal(d)}' for d in doc_dirs))
            text = re.sub(r'\(\n\n\)', '()', text)
        elif name.endswith('.py'):
            text = text.replace('DOCS = []', f'DOCS = {list(docs)!r}', 1) \
                       .replace('DOC_DIRS = []', f'DOC_DIRS = {list(doc_dirs)!r}', 1)
        dest = dest_dir / name
        # through a temporary file: a failed write (disk full) keeps the old wrapper whole
        configfile.write_atomic(dest, text.replace('\r\n', '\n').replace('\n', '\r\n')
                                if name.endswith('.cmd') else text, newline='')
        if name.endswith('.sh'):
            dest.chmod(0o755)
        written.append(f'.ralphex/scripts/{name}')
    return {'ok': True, 'files': [f'.ralphex/scripts/{n}' for n in names], 'written': written,
            'codex_command': f'.ralphex/scripts/{names[0]}'}


def write_wrapper(args):
    try:
        result = install_wrapper_at('.', args.docs, args.doc_dirs, args.windows, args.force)
    except WrapperRefused as exc:
        die(str(exc))
    emit(result)
