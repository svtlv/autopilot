"""The remote of a repository: its push URL and host, the repository URL that gh and glab
take, and the commit of a branch on it."""
import os
import re
import secrets
from urllib.parse import unquote, urlsplit

from . import common


def remote_host(url, folder=None):
    """'github', 'gitlab' or None, by the host name only, never by the project path.

    The real host of an SSH alias wins over the name in the URL.
    """
    names = (url_hostname(repo_url(url, folder)), url_hostname(url))
    return next((host for name in names for host in ('github', 'gitlab') if host in (name or '')),
                None)


def url_hostname(url):
    """The host name of a remote URL: https://, ssh:// or scp-like git@host:path."""
    url = (url or '').strip()
    if '://' in url:
        return urlsplit(url).hostname
    parts = scp_parts(url)
    return parts[1] if parts else None


def scp_parts(url):
    """(user, host, port, path) of a short SSH URL ([user@]host:path) as Git reads it, or None.

    Brackets hold an IPv6 address or host:port; the user can be inside or outside them.
    """
    found = re.match(r'^(?:([^@/\[\]]+)@)?\[([^\]/]+)\]:(.*)$', url)
    if found:
        user, host, path = found.groups()
        inner, _, host = host.rpartition('@')
        port = re.fullmatch(r'([^:]*):(\d+)', host)
        if port:
            host = port.group(1)
        return user or inner or None, host, port and port.group(2), path
    found = re.match(r'^(?:([^@/:]+)@)?([^:/]+):(.*)$', url)
    return (found.group(1), found.group(2), None, found.group(3)) if found else None


def safe_url(url):
    """url without user, password, token and query: for messages and logs.

    An insteadOf rule can put a credential into the URL that Git expands.
    """
    if '://' not in (url or ''):
        return url
    return re.sub(r'(?<=://)[^/?#]*@', '', url).split('?')[0].split('#')[0]


def ssh_choice(environ, folder=None):
    """(command, shell) of the ssh that Git uses in folder with the environment environ.

    The order of Git: GIT_SSH_COMMAND, core.sshCommand, GIT_SSH, ssh. shell: command is a
    shell command line (the first two), else the name or path of a program.
    """
    command = environ.get('GIT_SSH_COMMAND')
    if not command:
        env = {} if environ is os.environ else {'env': dict(environ)}
        code, out = common.run_quiet(['git', 'config', '--get', 'core.sshCommand'], cwd=folder,
                                     **env)
        command = out if code == 0 else ''
    if command:
        return command, True
    return environ.get('GIT_SSH') or 'ssh', False


def git_ssh(folder=None):
    """The argv start of the ssh that Git uses in folder. A Git alias runs a shell command in
    the same shell as Git does."""
    command, shell = ssh_choice(os.environ, folder)
    if shell:
        return ['git', '-c', f'alias.autopilot-ssh=!{command}', 'autopilot-ssh']
    return [command]


def ssh_address(alias, user=None, port=None, folder=None):
    """(host, port) that ssh connects to for an SSH host alias (~/.ssh/config), for the
    destination that Git uses.

    A `Match user` rule can give another host, so the user and the port go to ssh too.
    """
    argv = git_ssh(folder) + ['-G'] + (['-p', port] if port else [])
    code, out = common.run_quiet(argv + ['--', f'{user}@{alias}' if user else alias], cwd=folder)
    said = dict(re.findall(r'^(hostname|port) (\S+)$', out or '', re.M)) if code == 0 else {}
    return said.get('hostname', alias), said.get('port') or port or '22'


def ssh_hostname(alias, user=None, port=None, folder=None):
    """The real host of an SSH host alias, as the web address of the host names it."""
    host, _ = ssh_address(alias, user, port, folder)
    return {'ssh.github.com': 'github.com', 'altssh.gitlab.com': 'gitlab.com'}.get(host, host)


def ssh_url_parts(url):
    """(user, host, port, path) of an ssh:// URL as Git reads it.

    Git decodes the whole URL before it splits it, and it keeps the case of the host.
    """
    authority, _, path = unquote(url.split('://', 1)[1]).partition('/')
    user, _, host = authority.rpartition('@')
    port = re.search(r':(\d*)$', host)
    if port:
        host = host[:port.start()]
    return user or None, host.strip('[]'), port and port.group(1), path


def url_host(host):
    """host as a URL holds it: an IPv6 address goes in brackets."""
    return f'[{host}]' if ':' in host else host


def repo_url(url, folder=None):
    """The https URL of the repository of a remote URL, for --repo; None for a local path."""
    url = (url or '').strip()
    host = url_hostname(url)
    if not host or len(host) < 2 or host.startswith('-'):  # one letter: a Windows drive
        return None
    if '://' in url:
        parts = urlsplit(url)
        if parts.scheme in ('http', 'https'):
            host, path = parts.netloc.rsplit('@', 1)[-1], parts.path
        elif 'ssh' in parts.scheme:
            user, host, port, path = ssh_url_parts(url)
            host = url_host(ssh_hostname(host, user, port, folder))
        else:
            return None
    else:
        user, host, port, path = scp_parts(url)
        host = url_host(ssh_hostname(host, user, port, folder))
    path = path.strip('/').removesuffix('.git')
    return f'https://{host}/{path}' if '/' in path else None


def connect_url(url, folder=None):
    """A URL with the scheme, host and port that Git connects to, for a network check; None for a
    remote with no network host. `repo_url` names the web address instead: always https, with no
    SSH port."""
    url = (url or '').strip()
    host = url_hostname(url)
    if not host or len(host) < 2 or host.startswith('-'):  # one letter: a Windows drive
        return None
    if '://' in url:
        parts = urlsplit(url)
        if parts.scheme in ('http', 'https'):
            return f"{parts.scheme}://{parts.netloc.rsplit('@', 1)[-1]}"
        if 'ssh' not in parts.scheme:
            return None
        user, host, port, _ = ssh_url_parts(url)
    else:
        user, host, port, _ = scp_parts(url)
    host, port = ssh_address(host, user, port, folder)
    return f'ssh://{url_host(host)}:{port}'


def repo_args(url, folder=None):
    """--repo of the pushed remote: else gh and glab use their own default repository."""
    repo = repo_url(url, folder)
    return ['--repo', repo] if repo else []


def view_argv(host, url, fields):
    """The command that reads the pull or merge request at url ('github' or 'gitlab').

    fields: what gh puts in its JSON; glab prints all of them. The URL names the repository; glab
    takes only the number, so the repository is apart.
    """
    if host == 'github':
        return ['gh', 'pr', 'view', url, '--json', fields]
    return ['glab', 'mr', 'view', url.rstrip('/').rsplit('/', 1)[-1], '--repo',
            url.split('/-/')[0], '--output', 'json']


def remote_url(folder, remote, push=True):
    """The URL that Git uses for remote, '' when there is none.

    `get-url` applies insteadOf, and for a push also pushurl and pushInsteadOf.
    """
    argv = ['git', 'remote', 'get-url'] + (['--push'] if push else []) + [remote]
    code, out = common.run_quiet(argv, cwd=folder)
    return out.splitlines()[0] if code == 0 and out else ''


def push_urls(folder, remote):
    """Each URL that a push to remote goes to, [] when Git cannot say. `git push` writes to all of
    them, but `ls-remote` here reads the first one only."""
    code, out = common.run_quiet(['git', 'remote', 'get-url', '--push', '--all', remote],
                                 cwd=str(folder))
    return out.splitlines() if code == 0 else []


def local_place(path, folder=None):
    """The full path of a remote that is a local path. Git reads a relative one from the top of the
    worktree where it runs, so one text can be two repositories in two worktrees."""
    if not os.path.isabs(path):
        code, top = common.run_quiet(['git', 'rev-parse', '--show-toplevel'], cwd=folder,
                                     stderr='on-failure')
        path = os.path.join(top if code == 0 and top else folder or '', path)
    return os.path.realpath(path)


def push_place(url, folder=None):
    """The repository of a push URL, with no login. An SSH and an HTTPS URL of one repository of
    github.com or gitlab.com give the same text. Each other server keeps its exact path: `x` and
    `x.git` can be two repositories there. An SSH one also keeps its user and port: two ports can
    be two servers, and a short path starts in the home folder of the user. A local path is a full
    path (`local_place`): folder is the one where Git uses the URL."""
    url = (url or '').strip()
    host = url_hostname(url)
    if not host or len(host) < 2 or host.startswith('-'):  # a local path; one letter: a Windows drive
        return local_place(url, folder) if url and '://' not in url else safe_url(url)
    if '://' not in url:
        user, host, port, path = scp_parts(url)
    elif 'ssh' in urlsplit(url).scheme:
        user, host, port, path = ssh_url_parts(url)
        path = f'/{path}'
    elif host in ('github.com', 'gitlab.com'):
        return repo_url(url, folder) or safe_url(url)
    else:
        return safe_url(url).rstrip('/')
    if ssh_hostname(host, user, port, folder) in ('github.com', 'gitlab.com'):
        return repo_url(url, folder) or safe_url(url)
    host, port = ssh_address(host, user, port, folder)
    user = f"{user.split(':')[0]}@" if user else ''
    path = path if path.startswith('/') else f'/~/{path}'  # the form of Git for the home folder
    return f"ssh://{user}{url_host(host)}:{port}{path.rstrip('/')}"


def shown_url(url):
    """url as the line `To <url>` of `git push` shows it: with no login."""
    return re.sub(r'^([\w+.-]+://)?[^/]*@', r'\1', url)


def push_places(folder, remote):
    """`push_place` of each push URL of remote; [] when Git cannot say."""
    return [push_place(url, folder) for url in push_urls(folder, remote)]


def tracking_ref(folder, remote, branch, place):
    """The remote-tracking ref that a fetch of remote writes for branch, or None. None too when
    remote fetches from another repository than place (`push_place`): its ref is of a branch there."""
    if push_place(remote_url(folder, remote, push=False), folder) != place:
        return None
    ref, found = f'refs/heads/{branch}', None
    code, out = common.run_quiet(['git', 'config', '--get-all', f'remote.{remote}.fetch'],
                                 cwd=str(folder), stderr='on-failure')
    for spec in out.splitlines() if code == 0 else ():
        source, _, target = spec.lstrip('+').partition(':')
        start, star, end = source.lstrip('^').partition('*')
        if not (ref.startswith(start) and ref.endswith(end) and len(ref) >= len(start + end)
                if star else ref == start):
            continue
        if spec.startswith('^'):  # the remote does not fetch this branch
            return None
        found = found or target.replace('*', ref[len(start):len(ref) - len(end)])
    return found if found and found.startswith('refs/remotes/') else None


def git_remote(folder, recorded=None):
    """(remote name, its push URL): origin when it exists, else the first remote; (None, None).

    recorded (the remote of an epic) wins over both: its URL is '' when it was removed.
    """
    remote = recorded
    if not remote:
        _, remotes = common.run_quiet(['git', 'remote'], cwd=folder)
        remotes = (remotes or '').split()
        remote = 'origin' if 'origin' in remotes else (remotes[0] if remotes else None)
    if not remote:
        return None, None
    return remote, remote_url(folder, remote)


def git_config_env(key, value, env=None):
    """The environment that adds one config entry to a Git command (Git 2.31 or newer)."""
    env = os.environ if env is None else env
    count = env.get('GIT_CONFIG_COUNT') or ''
    n = int(count) if count.isdigit() else 0
    return {**env, 'GIT_CONFIG_COUNT': str(n + 1), f'GIT_CONFIG_KEY_{n}': key,
            f'GIT_CONFIG_VALUE_{n}': value}


def pinned_target(url):
    """(target, env) that name url and nothing else, for one Git command: a placeholder that the
    environment expands to url. The name of a remote can mean another URL at the next command."""
    # Git expands a URL only one time. The random part keeps other rules away from the
    # placeholder. The rule goes in the environment: url can hold a password, and `-c` shows it
    # in the process list and splits at the first `=`.
    target = f'autopilot-push-{secrets.token_hex(8)}:'
    return target, git_config_env(f'url.{url}.insteadOf', target)


def untracked_target(url):
    """`pinned_target` for a push that changes no remote-tracking ref. After a push to a URL, Git
    2.56 changes the ref of the one configured remote that pushes there, whatever its value. With
    two matching remotes it changes none, so the environment adds two."""
    target, env = pinned_target(url)
    for n in (1, 2):
        env = git_config_env(f'remote.{target[:-1]}-{n}.url', target, env)
    return target, env


def push_target(folder, remote):
    """(target, env) that name the place where a push to remote goes, for `ls-remote` and `fetch`.
    The target is the remote itself, or a placeholder that the environment expands to a push URL
    that differs from the fetch URL."""
    push = remote_url(folder, remote)
    if push and push != remote_url(folder, remote, push=False):
        # push is expanded already, and an insteadOf rule can change it again
        return pinned_target(push)
    return remote, None


def fetch_pushed(folder, remote, branch, timeout=300, url=None):
    """`git fetch` of branch from the place where a push to remote goes: (code, output). A commit
    that `remote_sha` found there is not always at the fetch URL of the remote (`pushurl`)."""
    return fetch_ref(folder, remote, f'refs/heads/{branch}', timeout, url)


def fetch_ref(folder, remote, ref, timeout=300, url=None):
    """`fetch_pushed` of a full ref name. url: as in `remote_read`."""
    target, env = pinned_target(url) if url else push_target(folder, remote)
    return common.run_quiet(['git', 'fetch', target, ref], cwd=str(folder), timeout=timeout,
                            env=env)


def remote_read(folder, remote, branch, url=None):
    """(commit, '') of branch where a push to remote goes ('' without such a branch), or (None,
    the error text of Git). The error text holds no login of a URL. url: read this push URL, also
    when remote names another one now."""
    target, env = pinned_target(url) if url else push_target(folder, remote)
    ref = f'refs/heads/{branch}'
    code, out = common.run_quiet(['git', 'ls-remote', '--heads', target, ref],
                                 cwd=folder, timeout=60, env=env, stderr='on-failure')
    if code != 0:
        return None, re.sub(r'(\w+://)[^/\s\'"]*@', r'\1', out or '')
    # the pattern of ls-remote matches the end of a name: refs/heads/x/refs/heads/<branch> too
    lines = (line.partition('\t') for line in out.splitlines())
    return next((sha for sha, _, name in lines if name == ref), ''), ''


def remote_sha(folder, remote, branch, url=None):
    """The commit of branch where a push to remote goes: '' without such a branch, None on error."""
    return remote_read(folder, remote, branch, url)[0]


def only_base_merges(folder, remote, base, since, head):
    """True when no other work than base on remote came after since: each commit that head has
    after since is a merge or a commit of base, and a merge of head into base changes no file (a
    merge commit can hold a change of its own). False also with no base on the remote, and with a
    Git before 2.38, which has no such trial merge. None when the base cannot be read."""
    tip, _ = remote_read(folder, remote, base)
    if not tip:
        return None if tip is None else False
    fetch_pushed(folder, remote, base)  # a failure shows below: Git does not have the tip
    code, out = common.run_quiet(
        ['git', 'rev-list', '--no-merges', '--max-count=1', head, f'^{since}', f'^{tip}'],
        cwd=folder, stderr=False)
    if code != 0:
        return None
    if out.strip():
        return False
    code, merged = common.run_quiet(['git', 'merge-tree', '--write-tree', '--no-messages', tip,
                                     head], cwd=folder, timeout=300, stderr=False)
    if code != 0:  # 1: a conflict; 129: an old Git
        return False if code in (1, 129) else None
    code, tree = common.run_quiet(['git', 'rev-parse', f'{tip}^{{tree}}'], cwd=folder, stderr=False)
    return merged.split()[:1] == tree.split() if code == 0 else None
