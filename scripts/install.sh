#!/bin/sh
# Install the autopilot CLI on Linux or macOS. It needs no root.
#
#   curl -fsSL https://raw.githubusercontent.com/svtlv/autopilot/master/scripts/install.sh | sh
#
# The script downloads the release archive, checks its SHA-256 against checksums.txt, checks the
# archive members, runs the staged launcher with --version and only then changes the install.
# The files go to <data>/<version>/ and <bin>/autopilot is a symbolic link to the launcher there.
# Old version folders stay: a running conductor or watchdog job holds the path of its entry file.
#
# Variables:
#   AUTOPILOT_VERSION      a pinned tag, for example v1.0.0 (default: the latest release)
#   AUTOPILOT_BIN_DIR      the folder of the link (default: $HOME/.local/bin).
#                          The Windows script has no such variable: it uses AUTOPILOT_INSTALL_DIR
#                          for its whole install folder.
#   AUTOPILOT_DATA_DIR     the folder of the version folders
#                          (default: ${XDG_DATA_HOME:-$HOME/.local/share}/autopilot)
#   AUTOPILOT_RELEASE_DIR  a local folder with the archive and checksums.txt (offline install and
#                          tests; it needs AUTOPILOT_VERSION)
set -eu

fail() {
    printf 'autopilot installer: %s\n' "$*" >&2
    exit 1
}

nl='
'
tmp=
stage=
old=
final=
newlink=
made_data=
data=

cleanup() {
    # a stop between the two moves of the swap: put the old folder back
    if [ -n "$old" ] && [ -d "$old" ]; then
        if [ -e "$final" ] || [ -L "$final" ]; then
            rm -rf "$old" || :
        else
            mv "$old" "$final" || :
        fi
    fi
    if [ -n "$newlink" ]; then rm -f "$newlink" || :; fi
    if [ -n "$stage" ]; then rm -rf "$stage" || :; fi
    if [ -n "$tmp" ]; then rm -rf "$tmp" || :; fi
    if [ -n "$made_data" ] && [ -n "$data" ]; then rmdir "$data" 2>/dev/null || :; fi
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM

release_dir=${AUTOPILOT_RELEASE_DIR:-}
tools='tar awk sed grep mktemp mkdir rm mv ln find chmod tr'
if [ -n "$release_dir" ]; then tools="$tools cp"; else tools="$tools curl"; fi
for tool in $tools; do
    command -v "$tool" >/dev/null 2>&1 || fail "required command not found: $tool"
done

# Python 3.9 or newer first, before any download (the launcher needs it)
check='import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)'
have_python=
for python in python3 python; do
    if command -v "$python" >/dev/null 2>&1 && "$python" -c "$check" >/dev/null 2>&1; then
        have_python=1
        break
    fi
done
if [ -z "$have_python" ] && command -v py >/dev/null 2>&1 && py -3 -c "$check" >/dev/null 2>&1; then
    have_python=1
fi
if [ -z "$have_python" ]; then
    {
        printf 'autopilot needs Python 3.9 or newer, and none was found. Install it first:\n'
        printf '  macOS:            brew install python   (or https://www.python.org/downloads/)\n'
        printf '  Debian, Ubuntu:   sudo apt install python3\n'
        printf '  Fedora:           sudo dnf install python3\n'
        printf 'Then run this installer again.\n'
    } >&2
    exit 1
fi

case "$(uname -s)" in
    Linux) os=linux ;;
    Darwin) os=darwin ;;
    *) fail "unsupported OS: $(uname -s)" ;;
esac

if command -v sha256sum >/dev/null 2>&1; then
    checksum() { sha256sum "$1" | awk '{print $1}'; }
elif command -v shasum >/dev/null 2>&1; then
    checksum() { shasum -a 256 "$1" | awk '{print $1}'; }
else
    fail 'sha256sum or shasum is required'
fi

absolute() {
    case $1 in
        /*) printf '%s\n' "$1" ;;
        *) printf '%s/%s\n' "$PWD" "$1" ;;
    esac
}

[ -n "${HOME:-}" ] || fail 'HOME is not set'
bin=$(absolute "${AUTOPILOT_BIN_DIR:-$HOME/.local/bin}")
data=$(absolute "${AUTOPILOT_DATA_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/autopilot}")

repository=https://github.com/svtlv/autopilot
tag=${AUTOPILOT_VERSION:-}
if [ -z "$tag" ]; then
    [ -z "$release_dir" ] || fail 'AUTOPILOT_RELEASE_DIR needs AUTOPILOT_VERSION'
    release=$(curl -fsSL --retry 3 https://api.github.com/repos/svtlv/autopilot/releases/latest) \
        || fail 'cannot look up the latest release'
    tag=$(printf '%s\n' "$release" | sed -n 's/.*"tag_name"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p')
fi
# The same tag format as TAG_PATTERN of scripts/build_release.py (a test compares them). A value
# with a line end is refused first: grep checks each line alone.
case $tag in
    *"$nl"*) fail 'invalid release tag: it has more than one line' ;;
esac
printf '%s\n' "$tag" | LC_ALL=C grep -Eq '^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-[0-9a-z-]+(\.[0-9a-z-]+)*)?$' \
    || fail "invalid release tag: $tag"
version=${tag#v}
archive=autopilot_${version}_${os}.tar.gz
final=$data/$version

# refuse a command path that is not a link of ours, before any download
link=$bin/autopilot
if [ -d "$link" ]; then
    fail "$link is a folder. Remove it first, then run this installer again"
fi
if [ -e "$link" ] && [ ! -L "$link" ]; then
    fail "$link is a regular file, not a link (a copied launcher or a package manager file). Remove it first, then run this installer again"
fi

tmp=$(mktemp -d) || fail 'cannot make a temporary folder'
if [ -n "$release_dir" ]; then
    printf 'Copying autopilot %s from %s...\n' "$version" "$release_dir"
    cp "$release_dir/$archive" "$tmp/$archive" || fail "cannot copy $archive from $release_dir"
    cp "$release_dir/checksums.txt" "$tmp/checksums.txt" || fail "cannot copy checksums.txt from $release_dir"
else
    printf 'Downloading autopilot %s for %s...\n' "$version" "$os"
    curl -fsSL --retry 3 "$repository/releases/download/$tag/$archive" -o "$tmp/$archive" \
        || fail "cannot download $archive"
    curl -fsSL --retry 3 "$repository/releases/download/$tag/checksums.txt" -o "$tmp/checksums.txt" \
        || fail 'cannot download checksums.txt'
fi
expected=$(awk -v asset="$archive" '$2 == asset {print $1}' "$tmp/checksums.txt")
case $expected in
    *"$nl"*) fail "missing or invalid checksum for $archive" ;;
esac
printf '%s\n' "$expected" | grep -Eq '^[a-fA-F0-9]{64}$' || fail "missing or invalid checksum for $archive"
expected=$(printf '%s' "$expected" | tr 'A-F' 'a-f')
actual=$(checksum "$tmp/$archive")
[ "$actual" = "$expected" ] || fail "checksum mismatch for $archive"

# List the members before any extraction: no absolute path, no `..` segment, only regular files and
# folders (no symbolic link, no hard link, no device).
tar -tzf "$tmp/$archive" >"$tmp/names" 2>/dev/null || fail "cannot read $archive"
tar -tvzf "$tmp/$archive" >"$tmp/types" 2>/dev/null || fail "cannot read $archive"
[ -s "$tmp/names" ] || fail "unsafe archive member: $archive is empty"
while IFS= read -r name; do
    case $name in
        '' | /* | .. | ../* | */.. | */../*) fail "unsafe archive member: $name" ;;
    esac
done <"$tmp/names"
awk '{ t = substr($0, 1, 1); if ((t != "-" && t != "d") || index($0, " link to ") || index($0, " -> ")) bad = 1 }
     END { exit bad }' "$tmp/types" || fail "unsafe archive member: a link or a special file in $archive"

# Extract into a new staging folder inside the data folder (the same file system as the target)
if [ ! -d "$data" ]; then made_data=1; fi
mkdir -p "$data" || fail "cannot make $data"
stage=$(mktemp -d "$data/.stage.XXXXXX") || fail "cannot write to $data"
chmod 755 "$stage"
tar -xzf "$tmp/$archive" -C "$stage" || fail "cannot extract $archive"

# Check the tree again: no link of any kind, a regular launcher and the entry file
[ -z "$(find "$stage" -type l)" ] || fail 'unsafe archive member: a symbolic link'
[ -z "$(find "$stage" ! -type f ! -type d)" ] || fail 'unsafe archive member: a special file'
[ -z "$(find "$stage" -type f -links +1)" ] || fail 'unsafe archive member: a hard link'
[ -f "$stage/autopilot" ] && [ ! -L "$stage/autopilot" ] || fail 'the archive has no regular launcher autopilot'
[ -f "$stage/lib/autopilot.py" ] || fail 'the archive has no lib/autopilot.py'
chmod 755 "$stage/autopilot"
# PYTHONDONTWRITEBYTECODE: no __pycache__ may enter the staged tree (it records the staging path)
line=$(cd "$tmp" && PYTHONDONTWRITEBYTECODE=1 "$stage/autopilot" --version 2>&1) \
    || fail "the staged launcher failed: $line"
[ "$line" = "autopilot $version" ] || fail "the staged launcher printed \"$line\", not \"autopilot $version\""

# From here the install changes. Swap the version folder: the old folder goes aside first, and
# comes back when the move fails.
if [ -e "$final" ] || [ -L "$final" ]; then
    printf 'Note: do not reinstall the same version while a flow runs.\n'
    old=$data/$version.old.$$
    mv "$final" "$old" || { old=; fail "cannot replace $final"; }
fi
if ! mv "$stage" "$final"; then
    fail "cannot move the new install to $final"
fi
stage=
if [ -n "$old" ]; then
    rm -rf "$old" || :
    old=
fi

# Replace the link by a new link and a rename: no moment without a command
mkdir -p "$bin" || fail "cannot make $bin"
newlink=$bin/.autopilot.new.$$
rm -f "$newlink"
ln -s "$final/autopilot" "$newlink" || fail "cannot make the link in $bin"
mv -f "$newlink" "$link" || fail "cannot replace $link"
newlink=

printf 'Installed %s to %s\n' "$tag" "$final"
printf 'The command is %s\n' "$link"
found=$(command -v autopilot 2>/dev/null || :)
if [ -n "$found" ] && [ "$found" != "$link" ]; then
    printf 'Note: another autopilot comes first on PATH: %s\n' "$found"
    printf 'Put %s before it on PATH, or remove the other one.\n' "$bin"
fi
case ":$PATH:" in
    *":$bin:"*) printf 'Verify with: autopilot --version\n' ;;
    *) printf 'Add %s to your shell PATH, then run: autopilot --version\n' "$bin" ;;
esac
