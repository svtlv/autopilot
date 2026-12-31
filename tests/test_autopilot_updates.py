"""The update check of the autopilot CLI and of the plugin. It starts no process and no request."""
import http.client
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'cli'))
from autopilot_driver import common, updates  # noqa: E402

API = 'https://api.github.com/repos/svtlv/autopilot/releases'
# tool -> the field of the doctor report that holds it, and a newer release of it
TOOLS = {'autopilot': 'v1.5.0', 'plugin': '2.25.0'}


def info():
    return {'cli': {}, 'router': {},
            'autopilot': {'version': '1.4.0', 'path': '/x/lib/autopilot.py', 'via': 'script'},
            'plugin': {'version': '2.24.0', 'host': 'claude', 'marketplace': 'svtlv-autopilot'}}


def reply(data):
    answer = mock.MagicMock()
    text = data if isinstance(data, str) else json.dumps(data)
    answer.__enter__.return_value.read.return_value = text.encode()
    return answer


def github(release=None, manifest=None, seen=None):
    """A fake urlopen: the list URLs give pre-releases only, as after many of them."""
    pre = [{'tag_name': f'v2.0.0-rc{n}', 'prerelease': True} for n in range(10, 0, -1)]

    def opener(req, timeout=None):
        if seen is not None:
            seen.append(req)
        url = req.full_url
        if url == f'{API}/latest':
            return reply(release)
        if url == updates.PLUGIN_MANIFEST:
            return reply(manifest)
        return reply(pre)
    return mock.patch.object(updates.urllib.request, 'urlopen', side_effect=opener)


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        patcher = mock.patch.dict(os.environ, {'AUTOPILOT_STATE_DIR': str(self.tmp / 'state')})
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop('AUTOPILOT_LATEST', None)


class Offer(Case):
    def check(self, latest):
        return {u['tool']: u for u in updates.pending_updates(info(), latest)}

    def test_a_newer_release_is_offered_for_each_tool(self):
        found = self.check(TOOLS)
        self.assertEqual(found['autopilot'], {
            'tool': 'autopilot', 'key': 'autopilot', 'installed': '1.4.0', 'latest': 'v1.5.0',
            'path': '/x/lib/autopilot.py', 'via': 'script'})
        self.assertEqual(found['plugin'], {
            'tool': 'plugin', 'key': 'plugin', 'installed': '2.24.0', 'latest': '2.25.0',
            'host': 'claude', 'marketplace': 'svtlv-autopilot', 'commands': [
                'claude plugin marketplace update svtlv-autopilot',
                'claude plugin update autopilot@svtlv-autopilot']})

    def test_only_a_new_major_version_of_the_cli_is_marked(self):
        marked = self.check({'autopilot': 'v2.0.0'})['autopilot']
        self.assertTrue(marked['new_major'])
        self.assertIn('new major version', updates.update_fix(marked))
        self.assertNotIn('new_major', self.check(TOOLS)['autopilot'])

    def test_the_same_or_an_older_or_no_release_is_not_offered(self):
        for latest in ({'autopilot': 'v1.4.0', 'plugin': '2.24.0'},
                       {'autopilot': 'v1.3.9', 'plugin': '2.3.0'},
                       {'autopilot': None, 'plugin': None}, {}):
            with self.subTest(latest=latest):
                self.assertEqual(self.check(latest), {})

    def test_a_report_with_no_plugin_and_no_cli_entry_offers_nothing(self):
        self.assertEqual(updates.pending_updates({'cli': {}, 'router': {}}, TOOLS), [])

    def test_a_skip_records_each_release_under_its_own_tool(self):
        os.environ['AUTOPILOT_LATEST'] = 'autopilot=v1.5.0,plugin=2.25.0'
        for tool, release in TOOLS.items():
            with self.subTest(tool=tool):
                updates.skip_updates([u for u in updates.pending_updates(info(), TOOLS)
                                      if u['tool'] == tool])
                self.assertEqual(updates.latest_versions()[2][tool], [release])
        self.assertEqual(updates.latest_versions()[2],
                         {tool: [release] for tool, release in TOOLS.items()})


class Lookup(Case):
    def test_both_releases_are_read_and_then_cached(self):
        with github({'tag_name': 'v1.5.0'}, {'version': '2.25.0'}) as opener:
            latest, how, _ = updates.latest_versions()
            self.assertEqual(how, 'fresh')
            self.assertEqual((latest['autopilot'], latest['plugin']), ('v1.5.0', '2.25.0'))
            calls = opener.call_count
            again, how, _ = updates.latest_versions()
        self.assertEqual((how, again, opener.call_count), ('cached', latest, calls))

    def test_a_skip_during_a_lookup_stays(self):
        def fetch():  # another session records a skip while this one waits for GitHub
            updates.skip_updates([{'tool': 'plugin', 'latest': '2.25.0'}])
            return dict.fromkeys(updates.UPDATE_KEYS)

        with mock.patch.object(updates, 'fetch_latest', side_effect=fetch):
            self.assertEqual(updates.latest_versions()[2], {'plugin': ['2.25.0']})
        self.assertEqual(updates.read_update_cache()['skipped'], {'plugin': ['2.25.0']})

    def test_a_lookup_that_ends_late_keeps_the_newer_releases(self):
        newer = dict.fromkeys(updates.UPDATE_KEYS, '2.26.0')

        def fetch():  # another session starts its lookup after this one and ends it first
            time.sleep(0.05)  # a coarse clock must move
            updates.write_update_cache({'checked': time.time(), 'latest': newer})
            return dict.fromkeys(updates.UPDATE_KEYS, '2.25.0')

        with mock.patch.object(updates, 'fetch_latest', side_effect=fetch):
            self.assertEqual(updates.latest_versions()[0], newer)
        self.assertEqual(updates.read_update_cache()['latest'], newer)

    def test_a_lookup_that_started_earlier_keeps_its_higher_release(self):
        # three lookups: the last one ends first with nothing, the first one adds its release
        other = {**dict.fromkeys(updates.UPDATE_KEYS), 'plugin': '2.25.0'}
        found = {**dict.fromkeys(updates.UPDATE_KEYS), 'plugin': '2.26.0'}

        def fetch():
            time.sleep(0.05)
            updates.write_update_cache({'checked': time.time(), 'latest': other})
            return found

        with mock.patch.object(updates, 'fetch_latest', side_effect=fetch):
            self.assertEqual(updates.latest_versions()[0], found)
        self.assertEqual(updates.read_update_cache()['latest'], found)

    def test_a_newer_lookup_that_failed_hides_no_release(self):
        def fetch():  # the other lookup started later, got nothing and ended first
            time.sleep(0.05)
            updates.write_update_cache({'checked': time.time(),
                                        'latest': dict.fromkeys(updates.UPDATE_KEYS)})
            return dict.fromkeys(updates.UPDATE_KEYS, '2.25.0')

        found = dict.fromkeys(updates.UPDATE_KEYS, '2.25.0')
        with mock.patch.object(updates, 'fetch_latest', side_effect=fetch):
            self.assertEqual(updates.latest_versions()[0], found)
        self.assertEqual(updates.latest_versions()[:2], (found, 'cached'))

    def test_a_later_lookup_that_fails_and_ends_last_hides_no_release(self):
        found = dict.fromkeys(updates.UPDATE_KEYS, '2.25.0')

        def fetch():  # another session started its lookup before this one and ends it first
            updates.write_update_cache({'checked': time.time() - 1, 'latest': found})
            return dict.fromkeys(updates.UPDATE_KEYS)

        with mock.patch.object(updates, 'fetch_latest', side_effect=fetch):
            self.assertEqual(updates.latest_versions()[0], found)
        self.assertEqual(updates.latest_versions()[:2], (found, 'cached'))

    def test_a_release_added_during_a_lookup_stays_when_that_lookup_fails(self):
        # a failed lookup is saved first; an older one adds its release and keeps that time
        empty = dict.fromkeys(updates.UPDATE_KEYS)
        updates.write_update_cache({'checked': time.time() - 1, 'latest': empty})
        found = {**empty, 'plugin': '2.25.0'}

        def fetch():
            cache = updates.read_update_cache()
            updates.write_update_cache({**cache, 'latest': found})
            return dict(empty)

        with mock.patch.object(updates, 'fetch_latest', side_effect=fetch):
            self.assertEqual(updates.latest_versions(force=True)[0], found)
        self.assertEqual(updates.read_update_cache()['latest'], found)

    def test_a_bad_release_or_time_in_the_cache_starts_a_lookup(self):
        found = dict.fromkeys(updates.UPDATE_KEYS, '2.25.0')
        good = {'checked': time.time(), 'latest': found}
        for bad in ({'latest': ['plugin']}, {'latest': 5}, {'latest': {**found, 'plugin': 52}},
                    {'checked': 'today'}):
            with self.subTest(bad=bad):
                updates.write_update_cache({**good, **bad})
                with mock.patch.object(updates, 'fetch_latest', return_value=found):
                    self.assertEqual(updates.latest_versions()[:2], (found, 'fresh'))

    def test_a_lookup_that_is_not_saved_reports_what_other_sessions_wrote(self):
        newer = dict.fromkeys(updates.UPDATE_KEYS, '2.26.0')

        def fetch():  # another session ends a later lookup and records a skip
            time.sleep(0.05)
            updates.update_cache_path().write_text(json.dumps(
                {'checked': time.time(), 'latest': newer, 'skipped': {'plugin': ['2.26.0']}}))
            return dict.fromkeys(updates.UPDATE_KEYS, '2.25.0')

        for failing in ('atomic_write', 'file_lock'):
            with self.subTest(failing=failing):
                updates.write_update_cache({})
                with mock.patch.object(common, failing, side_effect=OSError('busy')), \
                        mock.patch.object(updates, 'fetch_latest', side_effect=fetch):
                    self.assertEqual(updates.latest_versions(),
                                     (newer, 'fresh', {'plugin': ['2.26.0']}))

    def test_a_bad_skip_entry_is_left_out(self):
        for bad in (None, 5, {'2.25.0': 1}):
            with self.subTest(bad=bad):
                updates.write_update_cache({'skipped': {'plugin': bad, 'router': ['v1.0.0', 3]}})
                self.assertEqual(updates.latest_versions()[2], {'router': ['v1.0.0']})
        for bad in ('2.25.0', ['2.25.0'], 5):
            with self.subTest(skipped=bad):
                updates.write_update_cache({'skipped': bad})
                self.assertEqual(updates.latest_versions()[2], {})

    def test_a_cache_that_cannot_be_read_keeps_the_earlier_skips(self):
        self.assertTrue(updates.skip_updates([{'tool': 'plugin', 'latest': '2.25.0'}]))
        with mock.patch.object(Path, 'read_text', side_effect=PermissionError('in use')):
            self.assertFalse(updates.skip_updates([{'tool': 'autopilot', 'latest': 'v1.5.0'}]))
        self.assertEqual(updates.read_update_cache()['skipped'], {'plugin': ['2.25.0']})

    def test_a_write_of_the_cache_waits_for_its_lock(self):
        skip = threading.Thread(target=updates.skip_updates,
                                args=([{'tool': 'plugin', 'latest': '2.25.0'}],))
        with common.file_lock(updates.update_cache_path().with_suffix('.lock')):
            skip.start()
            skip.join(0.3)
            self.assertTrue(skip.is_alive())
            updates.write_update_cache({'checked': 1})  # the holder writes first
        skip.join(10)
        self.assertEqual(updates.read_update_cache(),
                         {'checked': 1, 'skipped': {'plugin': ['2.25.0']}})

    def test_a_late_reply_to_an_older_offer_keeps_the_newer_skip(self):
        # a failed write of a lookup leaves a cache with no sign of the release of the newer skip
        for newest in ('2.26.0', '2.25.0', None):
            with self.subTest(newest=newest):
                updates.write_update_cache({'latest': {'plugin': newest, 'router': newest}})
                for release in ('2.26.0', '2.25.0', '2.25.0'):
                    self.assertTrue(updates.skip_updates(
                        [{'tool': 'plugin', 'latest': release},
                         {'tool': common.ROUTER, 'latest': release}]))
                self.assertEqual(updates.read_update_cache()['skipped'],
                                 dict.fromkeys(('plugin', common.ROUTER), ['2.26.0', '2.25.0']))

    def test_a_skip_covers_its_release_with_and_without_the_v(self):
        for latest, release, covered in (('v1.5.0', '1.5.0', True), ('2.25.0', 'v2.25.0', True),
                                         ('v2.0.0', 'v2.0.0-rc1', False)):
            with self.subTest(latest=latest, release=release):
                self.assertIs(updates.was_skipped({'tool': 'autopilot', 'latest': latest},
                                                  {'autopilot': [release]}), covered)

    def test_a_skip_of_an_older_cli_stays(self):
        updates.write_update_cache({'skipped': {'plugin': '2.25.0'}})  # one release, no list
        self.assertEqual(updates.latest_versions()[2], {'plugin': ['2.25.0']})
        updates.skip_updates([{'tool': 'plugin', 'latest': '2.26.0'}])
        self.assertEqual(updates.read_update_cache()['skipped'], {'plugin': ['2.25.0', '2.26.0']})

    def test_a_skip_that_the_cache_cannot_take_is_not_saved(self):
        item = [{'tool': 'plugin', 'latest': '2.25.0'}]
        with mock.patch.object(updates, 'CACHE_LOCK_WAIT', 0.1), \
                common.file_lock(updates.update_cache_path().with_suffix('.lock')):
            self.assertFalse(updates.skip_updates(item))
        with mock.patch.object(common, 'atomic_write', side_effect=OSError('full')):
            self.assertFalse(updates.skip_updates(item))
        self.assertEqual(updates.read_update_cache(), {})

    def test_offline_gives_no_release_and_no_offer(self):
        with mock.patch.object(updates.urllib.request, 'urlopen', side_effect=OSError('down')):
            latest, how, _ = updates.latest_versions()
        self.assertEqual(how, 'fresh')
        for tool in TOOLS:
            with self.subTest(tool=tool):
                self.assertIsNone(latest[tool])
        self.assertEqual(updates.pending_updates(info(), latest), [])

    def test_a_failed_lookup_stays_cached_for_an_hour(self):
        updates.write_update_cache({'checked': time.time() - 60,
                                    'latest': dict.fromkeys(updates.UPDATE_KEYS)})
        with github() as opener:
            self.assertEqual(updates.latest_versions()[1], 'cached')
            self.assertEqual(opener.call_count, 0)

    def test_each_cache_expires_at_its_own_age(self):
        full = dict.fromkeys(updates.UPDATE_KEYS, 'v1.0.0')
        failed = dict.fromkeys(updates.UPDATE_KEYS)
        for latest, age, how in ((failed, updates.UPDATE_RETRY + 60, 'fresh'),
                                 (full, updates.UPDATE_RETRY + 60, 'cached'),
                                 (full, updates.UPDATE_INTERVAL - 60, 'cached'),
                                 (full, updates.UPDATE_INTERVAL + 60, 'fresh')):
            with self.subTest(latest=latest['cli'], age=age):
                updates.write_update_cache({'checked': time.time() - age, 'latest': latest})
                with github():
                    self.assertEqual(updates.latest_versions()[1], how)

    def test_a_forced_check_reads_past_a_fresh_cache(self):
        updates.write_update_cache({'checked': time.time(),
                                    'latest': dict.fromkeys(updates.UPDATE_KEYS, 'v1.0.0')})
        with github({'tag_name': 'v1.5.0'}):
            latest, how, _ = updates.latest_versions(force=True)
        self.assertEqual((how, latest['autopilot']), ('fresh', 'v1.5.0'))

    def test_a_cut_response_gives_no_release(self):
        answer = reply({})
        answer.__enter__.return_value.read.side_effect = http.client.IncompleteRead(b'{')
        with mock.patch.object(updates.urllib.request, 'urlopen', return_value=answer):
            for tool in TOOLS:
                with self.subTest(tool=tool):
                    self.assertIsNone(updates.lookup_latest(tool, 5))

    def test_a_cache_with_no_entry_for_a_tool_is_stale(self):
        for tool in TOOLS:
            with self.subTest(tool=tool):
                old = {key: 'v1.0.0' for key in updates.UPDATE_KEYS if key != tool}
                updates.write_update_cache({'checked': time.time(), 'latest': old})
                with github({'tag_name': 'v1.5.0'}, {'version': '2.25.0'}):
                    latest, how, _ = updates.latest_versions()
                self.assertEqual((how, latest[tool]), ('fresh', TOOLS[tool]))

    def test_the_fake_releases_stand_in_for_github(self):
        os.environ['AUTOPILOT_LATEST'] = 'autopilot=v9.0.0'
        with github() as opener:
            latest = updates.fetch_latest()
        self.assertEqual(opener.call_count, 0)
        self.assertEqual((latest['autopilot'], latest['plugin']), ('v9.0.0', None))

    def test_many_pre_releases_do_not_hide_the_stable_release(self):
        seen = []
        with github({'tag_name': 'v1.5.0'}, seen=seen):
            self.assertEqual(updates.lookup_latest('autopilot', 5), 'v1.5.0')
        self.assertEqual([req.full_url for req in seen], [f'{API}/latest'])
        self.assertTrue(seen[0].get_header('User-agent').startswith('autopilot-cli/'))
        self.assertIsNone(seen[0].get_header('Authorization'))

    def test_only_a_full_release_with_a_plain_tag_is_accepted(self):
        for release in ({'tag_name': 'v1.5.0', 'prerelease': True},
                        {'tag_name': 'v1.5.0', 'draft': True}, {'tag_name': 'v1.5.0-rc1'},
                        {'tag_name': '1.5.0'}, {'tag_name': None}, {}, [], 'not json {'):
            with self.subTest(release=release), github(release):
                self.assertIsNone(updates.lookup_latest('autopilot', 5))

    def test_a_bad_manifest_gives_no_plugin_version(self):
        for manifest in ({'version': '2.25'}, {'version': 'v2.25.0'}, {'version': '2.25.0-rc1'},
                         {'version': 3}, {}, ['2.25.0'], '<html>'):
            with self.subTest(manifest=manifest), github(manifest=manifest):
                self.assertIsNone(updates.lookup_latest('plugin', 5))


class Commands(unittest.TestCase):
    def test_each_host_has_its_commands(self):
        self.assertEqual(updates.plugin_commands('claude', 'svtlv-cc-stuff'), [
            'claude plugin marketplace update svtlv-cc-stuff',
            'claude plugin update autopilot@svtlv-cc-stuff'])
        self.assertEqual(updates.plugin_commands('codex', 'svtlv-autopilot'), [
            'codex plugin marketplace upgrade svtlv-autopilot',
            'codex plugin add autopilot@svtlv-autopilot'])

    def test_no_command_for_an_unknown_host_or_a_bad_marketplace(self):
        for host, marketplace in (('cursor', 'm'), (None, 'm'), ('claude', ''), ('claude', None),
                                  ('claude', '-x'), ('codex', 'a b'), ('codex', 'm;rm -rf .')):
            with self.subTest(host=host, marketplace=marketplace):
                self.assertEqual(updates.plugin_commands(host, marketplace), [])


class FixText(unittest.TestCase):
    def test_the_brew_step_gives_no_command_that_skips_the_version_check(self):
        fix = updates.update_fix({'key': 'autopilot', 'via': 'brew'})
        self.assertNotIn('brew upgrade', fix)
        self.assertIn('install.md', fix)

    def test_each_install_way_of_the_cli_has_its_step(self):
        for via, part in (('brew', 'check the version of the cask first'),
                          ('script', 'install script of your system with AUTOPILOT_VERSION=v1.5.0'),
                          (None, 'install.md')):
            with self.subTest(via=via):
                self.assertIn(part, updates.update_fix(
                    {'key': 'autopilot', 'via': via, 'latest': 'v1.5.0'}))

    def test_the_plugin_step_has_the_commands_or_names_the_document(self):
        for host, marketplace, part in (
                ('codex', 'm', '`codex plugin add autopilot@m`; a new session loads it'),
                (None, 'm', 'install.md'), ('claude', None, 'install.md')):
            with self.subTest(host=host, marketplace=marketplace):
                plugin = {'version': '2.24.0', 'host': host, 'marketplace': marketplace}
                found = updates.pending_updates(
                    {'cli': {}, 'router': {}, 'plugin': plugin}, TOOLS)[0]
                self.assertEqual('note' in found, not found['commands'])
                self.assertIn(part, updates.update_fix(found))


class InstallWay(Case):
    def way(self, *parts, **env):
        for name in ('AUTOPILOT_DATA_DIR', 'XDG_DATA_HOME', 'LOCALAPPDATA'):
            os.environ.pop(name, None)
        os.environ.update({name: str(value) for name, value in env.items()})
        return updates.cli_install_via(self.tmp.joinpath(*parts, 'autopilot.py'))

    def test_brew_keeps_the_cli_in_the_caskroom(self):
        self.assertEqual(self.way('Caskroom', 'autopilot', '1.4.0', 'lib'), 'brew')

    def test_the_installer_of_posix_makes_a_version_folder(self):
        self.assertEqual(self.way('share', 'autopilot', '1.4.0', 'lib',
                                  XDG_DATA_HOME=self.tmp / 'share'), 'script')
        self.assertEqual(self.way('own', '1.5.0-rc1', 'lib',
                                  AUTOPILOT_DATA_DIR=self.tmp / 'own'), 'script')

    def test_the_installer_of_posix_has_a_default_folder(self):
        with mock.patch.object(updates.Path, 'home', return_value=self.tmp):
            self.assertEqual(self.way('.local', 'share', 'autopilot', '1.4.0', 'lib'), 'script')

    def test_the_installer_of_windows_makes_one_folder(self):
        self.assertEqual(self.way('local', 'Programs', 'autopilot', 'lib',
                                  LOCALAPPDATA=self.tmp / 'local'), 'script')

    def test_another_place_is_unknown(self):
        data = self.tmp / 'data'
        for parts in (('repo', 'cli'), ('other', '1.4.0', 'lib'), ('data', 'mine', 'lib')):
            with self.subTest(parts=parts):
                self.assertIsNone(self.way(*parts, AUTOPILOT_DATA_DIR=data))


if __name__ == '__main__':
    unittest.main()
