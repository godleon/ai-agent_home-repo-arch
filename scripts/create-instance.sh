#!/usr/bin/env bash
# Create a new, independent Home Repo instance from instance-template/.
# Usage: scripts/create-instance.sh TARGET
# Refuses (exit 1, nothing written) unless TARGET is outside this framework checkout,
# absent or an empty directory, and not inside any other Git working tree.
# A failure after writing began exits non-zero and leaves TARGET for inspection; nothing is deleted.
set -euo pipefail

# Caller-provided repository selectors must not redirect the checks or `git init`.
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES \
  GIT_CEILING_DIRECTORIES GIT_COMMON_DIR GIT_NAMESPACE

WRITING=
failed() {
  echo "create-instance: failed after writing began; $TARGET is incomplete and was left as is (nothing was deleted)" >&2
}
die() {
  echo "create-instance: $*" >&2
  [ -z "$WRITING" ] || failed
  exit 1
}
trap '[ -z "$WRITING" ] || failed' ERR

[ $# -eq 1 ] && [ -n "$1" ] || die "usage: $0 TARGET"

NL=$'\n'
# Preserve path bytes across command substitution until they have been checked.
physical_dir() { (CDPATH= cd -P -- "$1" && printf '%s.' "$PWD"); }
FRAMEWORK=$(physical_dir "$(dirname -- "$0")/..") || die "cannot locate framework"
FRAMEWORK=${FRAMEWORK%.}
case "$FRAMEWORK" in *"$NL"*) die "framework path contains a newline" ;; esac
TEMPLATE="$FRAMEWORK/instance-template"
[ -f "$TEMPLATE/SETUP.md" ] || die "template not found: $TEMPLATE"

# Canonical TARGET: physical path of the nearest existing ancestor plus the missing tail.
# Reject ambiguous parent traversals before creating any missing directory.
case "/$1/" in */../*) die "target must not contain a '..' component" ;; esac
# $(...) strips trailing newlines, so a path with a newline could resolve to a sibling.
case "$1" in *"$NL"*) die "target must not contain a newline" ;; esac
ANCESTOR=$1 TAIL=
while [ ! -e "$ANCESTOR" ]; do
  [ ! -L "$ANCESTOR" ] || die "target contains a dangling symlink"
  TAIL="/$(basename "$ANCESTOR")$TAIL"
  ANCESTOR=$(dirname "$ANCESTOR")
done
[ -d "$ANCESTOR" ] || die "not a directory: $ANCESTOR"
ANCESTOR=$(physical_dir "$ANCESTOR") || die "cannot resolve target directory"
ANCESTOR=${ANCESTOR%.}
case "$ANCESTOR" in *"$NL"*) die "target resolves to a path with a newline" ;; esac
TARGET="${ANCESTOR%/}$TAIL"

case "$TARGET/" in
  "$FRAMEWORK"/*) die "target is inside the framework checkout: $TARGET" ;;
esac
if [ -e "$TARGET" ]; then
  [ -d "$TARGET" ] || die "target is not a directory: $TARGET"
  # `ls -A` fails on a directory it cannot list; a glob would silently expand to nothing.
  # `-q` prints control characters as '?', so a name made of newlines is not stripped away.
  LISTING=$(ls -Aq -- "$TARGET") || die "cannot list the target directory: $TARGET"
  [ -z "$LISTING" ] || die "target directory is not empty: $TARGET"
fi
if git -C "$ANCESTOR" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  die "target would be inside the Git working tree $(git -C "$ANCESTOR" rev-parse --show-toplevel)"
fi
# Any .git entry in an ancestor counts, even one Git cannot read (it then reports "not a git repository").
DIR=$ANCESTOR
while :; do
  [ ! -e "$DIR/.git" ] && [ ! -L "$DIR/.git" ] || die "target would be inside a directory with Git metadata: $DIR"
  [ "$DIR" != / ] || break
  DIR=$(dirname "$DIR")
done

SOURCE=unknown
if [ -e "$FRAMEWORK/.git" ]; then
  SOURCE=$(git -C "$FRAMEWORK" rev-parse HEAD) || die "cannot read the framework commit"
  CHANGES=$(git -C "$FRAMEWORK" status --porcelain -- instance-template) || die "cannot read the framework status"
  [ -z "$CHANGES" ] || SOURCE="$SOURCE+dirty"
fi

WRITING=1
if [ ! -e "$TARGET" ]; then
  mkdir -p "$(dirname "$TARGET")"
  mkdir "$TARGET"   # fails instead of reusing a directory that appeared meanwhile
fi
cp -R "$TEMPLATE/." "$TARGET/"
git -C "$TARGET" init -q

[ "$(git -C "$TARGET" rev-parse --show-toplevel)" = "$TARGET" ] || die "Git root is not $TARGET"
REMOTES=$(git -C "$TARGET" remote) || die "cannot list the remotes of $TARGET"
[ -z "$REMOTES" ] || die "new instance unexpectedly has a remote"
grep -qx 'status: uninitialized' "$TARGET/SETUP.md" || die "SETUP.md is not status: uninitialized"

echo "instance: $TARGET"
echo "framework commit: $SOURCE"
echo "next: start your harness in $TARGET and ask it to initialize this Home Repo"
