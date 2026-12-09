#!/usr/bin/env python3
"""Create an uninitialized Home Repo from the template next to this script."""

import argparse
from datetime import date
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile


class CreationError(Exception):
    pass


def git(directory, *args, isolated=False, check=True):
    # Inherited GIT_DIR, GIT_WORK_TREE, GIT_CONFIG_COUNT, etc. must not
    # redirect commands to a different repo or mask an enclosing repo.
    env = {key: value for key, value in os.environ.items()
           if not key.upper().startswith("GIT_")}
    env.update(LC_ALL="C", GIT_DISCOVERY_ACROSS_FILESYSTEM="1")
    if isolated:
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    result = subprocess.run(
        ["git", "-C", os.fspath(directory), *args],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    if check and result.returncode:
        detail = os.fsdecode(result.stderr).strip()
        raise CreationError(f"git {' '.join(args)} failed ({result.returncode}): {detail}")
    return result


def git_root(directory):
    output = git(directory, "rev-parse", "--show-toplevel").stdout
    return Path(os.fsdecode(output.removesuffix(b"\n"))).resolve(strict=True)


def require_outside_git(directory):
    probe = git(directory, "rev-parse", "--is-inside-work-tree", check=False)
    if probe.returncode == 0:
        # Also reject bare repositories and directories inside Git metadata.
        raise CreationError(f"target parent is inside a Git repository: {directory}")
    if not (probe.returncode == 128 and
            probe.stderr.startswith(b"fatal: not a git repository ")):
        raise CreationError(f"cannot check target parent {directory}: "
                            f"{os.fsdecode(probe.stderr).strip()}")


def path_info(path):
    try:
        return path.lstat()
    except FileNotFoundError:
        return None


def identity(info):
    return info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode)


def empty_target(path):
    info = path_info(path)
    if info is None:
        return None
    if not stat.S_ISDIR(info.st_mode):
        raise CreationError(f"target is not a real directory: {path}")
    with os.scandir(path) as entries:
        if next(entries, None) is not None:
            raise CreationError(f"target directory is not empty: {path}")
    return identity(info)


class CreatedPaths:
    """Roll back only entries we created, never recursively remove the target."""

    def __init__(self):
        self.entries = []

    def mkdir(self, path):
        path.mkdir()  # Fail if anything else has claimed this name.
        self.entries.append((path, identity(path.lstat())))

    def copy_tree(self, source, target):
        for entry in source.iterdir():
            destination = target / entry.name
            mode = entry.lstat().st_mode
            if stat.S_ISDIR(mode):
                self.mkdir(destination)
                self.copy_tree(entry, destination)
            elif stat.S_ISREG(mode):
                with entry.open("rb") as src, destination.open("xb") as dst:
                    self.entries.append((destination, identity(os.fstat(dst.fileno()))))
                    shutil.copyfileobj(src, dst)
                shutil.copymode(entry, destination)
            else:
                raise CreationError(f"unsupported template entry: {entry.relative_to(source)}")

    def rollback(self):
        for path, original in reversed(self.entries):
            try:
                current = path_info(path)
                if current is None or identity(current) != original:
                    continue
                if stat.S_ISDIR(current.st_mode):
                    path.rmdir()  # Leave directories containing other data alone.
                else:
                    path.unlink()
            except OSError as exc:
                print(f"create_home.py: rollback could not remove {path}: {exc}",
                      file=sys.stderr)


def record_creation(setup, commit):
    if not stat.S_ISREG(setup.lstat().st_mode):
        raise CreationError("template SETUP.md must be a regular file")
    lines = setup.read_text(encoding="utf-8").splitlines()
    if [line for line in lines if line.startswith("status:")] != ["status: uninitialized"]:
        raise CreationError("template SETUP.md must have status: uninitialized")
    fields = {
        "- 框架來源（URL@commit）：": commit,
        "- 建立日期：": date.today().isoformat(),
        "- Git root 驗證：": "已確認為實例根目錄（`git rev-parse --show-toplevel`）",
    }
    for label, value in fields.items():
        if lines.count(label) != 1:
            raise CreationError(f"expected one blank field in template SETUP.md: {label}")
        lines[lines.index(label)] = f"{label}{value}"
    setup.write_text("\n".join(lines) + "\n", encoding="utf-8")


def create_home(argument):
    if not argument:
        raise CreationError("TARGET must not be empty")
    framework = Path(__file__).resolve().parent
    requested = Path(argument)
    requested_info = path_info(requested)
    if requested_info is not None and stat.S_ISLNK(requested_info.st_mode):
        raise CreationError(f"target must not be a symbolic link: {requested}")
    target = requested.resolve()
    if target == framework or framework in target.parents:
        raise CreationError(f"target is inside the framework checkout: {target}")
    original = empty_target(target)

    # Git needs an existing directory for discovery even when TARGET's
    # immediate parent does not exist yet.
    missing_parents = []
    parent = target.parent
    while path_info(parent) is None:
        missing_parents.append(parent)
        parent = parent.parent
    require_outside_git(parent)
    if git_root(framework) != framework:
        raise CreationError("create_home.py must be run from a framework checkout")
    commit = git(framework, "rev-parse", "--verify", "HEAD^{commit}").stdout.strip()
    if not re.fullmatch(rb"(?:[0-9a-f]{40}|[0-9a-f]{64})", commit):
        raise CreationError("could not determine the framework commit")

    owned = CreatedPaths()
    success = False
    try:
        for directory in reversed(missing_parents):
            owned.mkdir(directory)
        with tempfile.TemporaryDirectory(prefix=".create-home-", dir=target.parent) as temp:
            stage = Path(temp) / "repo"
            # Copy dotfiles but not Git metadata from the framework template.
            shutil.copytree(framework / "instance-template", stage,
                            ignore=shutil.ignore_patterns(".git"), symlinks=True)
            record_creation(stage / "SETUP.md", commit.decode("ascii"))
            git(stage, "init", "--template=", isolated=True)

            # Recheck just before publishing, then use exclusive creates for
            # every entry rather than merging with or replacing anything.
            require_outside_git(target.parent)
            if empty_target(target) != original:
                raise CreationError(f"target changed while preparing the repo: {target}")
            if original is None:
                owned.mkdir(target)
            owned.copy_tree(stage, target)
            if git_root(target) != target:
                raise CreationError(f"Git root does not match target: {target}")
            if git(target, "remote", "-v").stdout:
                raise CreationError("new repository must not have any Git remotes")
        success = True
    finally:
        if not success:
            owned.rollback()
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("TARGET", help="new or empty directory outside any Git repository")
    args = parser.parse_args()
    try:
        target = create_home(args.TARGET)
    except (CreationError, OSError, RuntimeError, UnicodeError) as exc:
        print(f"create_home.py: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("create_home.py: interrupted", file=sys.stderr)
        return 130
    print(f"已建立尚未初始化的 Home Repo：{target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
