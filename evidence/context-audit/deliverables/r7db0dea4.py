#!/usr/bin/env python3
"""Create a standalone, uninitialized Home Repo from this checkout."""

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


def git_environment():
    # Do not let a caller's repository, Git config, or discovery ceiling
    # redirect writes or hide an enclosing working tree.
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_DISCOVERY_ACROSS_FILESYSTEM="1", LC_ALL="C")
    return env


def git(cwd, env, *args, allow_no_repo=False):
    result = subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True)
    if result.returncode == 0:
        return result.stdout
    if (allow_no_repo and result.returncode == 128
            and result.stderr.startswith(b"fatal: not a git repository (")):
        return None
    detail = os.fsdecode(result.stderr).strip()
    raise CreationError(f"git {' '.join(args)} failed in {cwd}: {detail or result.returncode}")


def git_root(directory, env):
    output = git(directory, env, "rev-parse", "--show-toplevel")
    return Path(os.fsdecode(output[:-1])).resolve(strict=True)


def existing_directory(path):
    """Return False for a missing path; reject paths that are not directories."""
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return False
    if not stat.S_ISDIR(mode):
        raise CreationError(f"Not a directory: {path}")
    return True


def make_directory(path, created):
    path.mkdir()
    created.append((path, path.lstat()))


def copy_contents(source, destination, created, *, omit_git=False):
    for entry in source.iterdir():
        if omit_git and entry.name.casefold() == ".git":
            continue
        target = destination / entry.name
        mode = entry.lstat().st_mode
        if stat.S_ISDIR(mode):
            make_directory(target, created)
            copy_contents(entry, target, created, omit_git=omit_git)
        elif stat.S_ISREG(mode):
            # Exclusive creation, even if a file appears after the empty check.
            def opener(path, flags):
                return os.open(path, flags, mode & 0o777)

            with entry.open("rb") as src, open(target, "xb", opener=opener) as dst:
                created.append((target, os.fstat(dst.fileno())))
                shutil.copyfileobj(src, dst)
        else:
            raise CreationError(f"Cannot copy a symlink or special file: {entry}")


def setup_text(setup, commit):
    if not stat.S_ISREG(setup.lstat().st_mode):
        raise CreationError("Template SETUP.md must be a regular file")
    text = setup.read_text(encoding="utf-8")
    if re.findall(r"^status:.*$", text, re.MULTILINE) != ["status: uninitialized"]:
        raise CreationError("Template SETUP.md must have status: uninitialized")
    values = {
        "框架來源（URL@commit）": commit,
        "建立日期": date.today().isoformat(),
        "Git root 驗證": "通過（`git rev-parse --show-toplevel`）",
    }
    for label, value in values.items():
        field = f"- {label}："
        if text.splitlines().count(field) != 1:
            raise CreationError(f"Missing or ambiguous blank SETUP.md field: {label}")
        text = re.sub(rf"^{re.escape(field)}$", field + value, text, flags=re.MULTILINE)
    return text


def rollback(created):
    # Never recursively remove the target or delete files that were not ours.
    for path, original in reversed(created):
        try:
            if not os.path.samestat(path.lstat(), original):
                continue
            if stat.S_ISDIR(original.st_mode):
                path.rmdir()
            else:
                path.unlink()
        except FileNotFoundError:
            pass
        except OSError as exc:
            print(f"create_home.py: could not roll back {path}: {exc}", file=sys.stderr)


def create_home(requested):
    framework = Path(__file__).resolve().parent
    template = framework / "instance-template"
    if requested.is_symlink():
        raise CreationError(f"Target must not be a symlink: {requested}")
    target = requested.resolve()
    if target == framework or framework in target.parents:
        raise CreationError("Target must be outside the framework checkout")
    target_exists = existing_directory(target)
    if target_exists and any(target.iterdir()):
        raise CreationError(f"Target directory is not empty: {target}")

    # Find a directory Git can inspect even when several parents are missing.
    missing = [] if target_exists else [target]
    ancestor = target.parent
    while not existing_directory(ancestor):
        missing.append(ancestor)
        ancestor = ancestor.parent

    env = git_environment()
    if git(ancestor, env, "rev-parse", "--is-inside-work-tree", allow_no_repo=True) is not None:
        raise CreationError(f"Target parent is inside a Git repository: {ancestor}")
    if git_root(framework, env) != framework:
        raise CreationError("The script must be run from a framework Git checkout")
    commit = git(framework, env, "rev-parse", "--verify", "HEAD^{commit}").strip().decode("ascii")
    if not existing_directory(template):
        raise CreationError(f"Template directory is missing: {template}")
    setup = setup_text(template / "SETUP.md", commit)

    created = []
    try:
        for directory in reversed(missing):
            make_directory(directory, created)
        if any(target.iterdir()):
            raise CreationError(f"Target directory is not empty: {target}")
        # Prepare Git metadata privately on the target filesystem, without
        # running git init against a destination that may contain user data.
        with tempfile.TemporaryDirectory(prefix=".create-home-", dir=target) as temp:
            stage = Path(temp)
            git(stage, env, "init", "--quiet", "--template=")
            copy_contents(template, stage, [], omit_git=True)
            (stage / "SETUP.md").write_text(setup, encoding="utf-8")
            copy_contents(stage, target, created)
        if git_root(target, env) != target:
            raise CreationError("Git working tree root does not match the target")
        if git(target, env, "remote", "-v"):
            raise CreationError("New Home Repo unexpectedly has a remote")
    except (Exception, KeyboardInterrupt):
        rollback(created)
        raise
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", metavar="TARGET", type=Path)
    args = parser.parse_args()
    try:
        target = create_home(args.target)
    except (CreationError, OSError, ValueError, RuntimeError) as exc:
        print(f"create_home.py: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("create_home.py: interrupted", file=sys.stderr)
        return 130
    print(f"Created uninitialized Home Repo: {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
