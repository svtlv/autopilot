"""The paths from the driver in `cli/` to the files of the plugin in `plugin/`.

Before the split, the driver counted folders up from its own file to find the plugin around it.
Now `cli/` and `plugin/` are neighbours in a checkout, and this module is the one place that
knows it:

- `PLUGIN`: the `plugin/` folder next to `cli/`.
- `MANIFEST_FOLDERS` and `manifest_path`: the manifest of the plugin for each host.
- `SKILL`, `DECISION_MODEL` and `ASSETS`: the paths inside `plugin/`, as parts of a path.
- `plugin_file`: the file of one such path.

This is a bridge for the move only. It works only in a checkout. Story 7 (the driver as a
package) and story 8 (the plugin that finds the driver) delete this module.
"""
from . import common

PLUGIN = common.SCRIPT.parent.parent / 'plugin'

CLAUDE = '.claude-plugin'
CODEX = '.codex-plugin'
MANIFEST_FOLDERS = (CLAUDE, CODEX)
MANIFEST_NAME = 'plugin.json'

# the paths inside the plugin folder, as parts of a path
SKILL = ('skills', 'autopilot', 'SKILL.md')
DECISION_MODEL = ('skills', 'autopilot-design', 'references', 'decision-model.md')
ASSETS = ('skills', 'autopilot-setup', 'assets')


def manifest_path(folder):
    """The manifest file of the plugin in folder (`CLAUDE` or `CODEX`); the file may be absent."""
    return PLUGIN / folder / MANIFEST_NAME


def plugin_file(parts):
    """The path of parts (`SKILL`, `DECISION_MODEL`, `ASSETS`) in the plugin folder."""
    return PLUGIN.joinpath(*parts)
