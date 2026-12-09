#!/usr/bin/env bash
# Create a new, independent Home Repo instance from instance-template/.
# Usage: scripts/create-instance.sh TARGET
# Refuses (exit 1, nothing written) unless TARGET is outside this framework checkout,
# absent or an empty directory, and not inside any other Git working tree.
set -euo pipefail

# Caller-provided repository selectors must not redirect the checks or `git init`.
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES \
  GIT_CEILING_DIRECTORIES GIT_COMMON_DIR GIT_NAMESPACE

die() { echo "create-instance: $*" >&2; exit 1; }

[ $# -eq 1 ] && [ -n "$1" ] || die "usage: $0 TARGET"

FRAMEWORK=$(cd "$(dirname "$0")/.." && pwd -P)
TEMPLATE="$FRAMEWORK/instance-template"
[ -f "$TEMPLATE/SETUP.md" ] || die "template not found: $TEMPLATE"

# Canonical TARGET: physical path of the nearest existing ancestor plus the missing tail.
# Reject ambiguous parent traversals before creating any missing directory.
case "/$1/" in */../*) die "target must not contain a '..' component" ;; esac
ANCESTOR=$1 TAIL=
while [ ! -e "$ANCESTOR" ]; do
  [ ! -L "$ANCESTOR" ] || die "target contains a dangling symlink"
  TAIL="/$(basename "$ANCESTOR")$TAIL"
  ANCESTOR=$(dirname "$ANCESTOR")
done
[ -d "$ANCESTOR" ] || die "not a directory: $ANCESTOR"
ANCESTOR=$(cd "$ANCESTOR" && pwd -P)
TARGET="${ANCESTOR%/}$TAIL"

case "$TARGET/" in
  "$FRAMEWORK"/*) die "target is inside the framework checkout: $TARGET" ;;
esac
if [ -e "$TARGET" ]; then
  [ -d "$TARGET" ] || die "target is not a directory: $TARGET"
  shopt -s dotglob nullglob
  contents=("$TARGET"/*)
  [ "${#contents[@]}" -eq 0 ] || die "target directory is not empty: $TARGET"
fi
if git -C "$ANCESTOR" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  die "target would be inside the Git working tree $(git -C "$ANCESTOR" rev-parse --show-toplevel)"
fi

SOURCE=$(git -C "$FRAMEWORK" rev-parse HEAD 2>/dev/null || echo unknown)
if [ "$SOURCE" != unknown ] && [ -n "$(git -C "$FRAMEWORK" status --porcelain -- instance-template)" ]; then
  SOURCE="$SOURCE+dirty"
fi

mkdir -p "$TARGET"
cp -R "$TEMPLATE/." "$TARGET/"
git -C "$TARGET" init -q

[ "$(git -C "$TARGET" rev-parse --show-toplevel)" = "$TARGET" ] || die "Git root is not $TARGET"
[ -z "$(git -C "$TARGET" remote)" ] || die "new instance unexpectedly has a remote"
grep -qx 'status: uninitialized' "$TARGET/SETUP.md" || die "SETUP.md is not status: uninitialized"

echo "instance: $TARGET"
echo "framework commit: $SOURCE"
echo "next: start your harness in $TARGET and ask it to initialize this Home Repo"
