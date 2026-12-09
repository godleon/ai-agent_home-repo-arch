#!/usr/bin/env python3
"""Create an independent, uninitialized Home Repo from this checkout."""

import argparse
from datetime import date
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile


class CreationError(Exception):
    pass


class CreatedPaths:
    """On failure, remove only entries that this invocation created."""

    def __init__(self):
        self.entries = []

    def mkdir(self, path):
        path.mkdir()
        self.entries.append((path, path.lstat(), True))

    def open_file(self, path):
        stream = path.open("xb")
        self.entries.append((path, os.fstat(stream.fileno()), False))
        return stream

    def rollback(self):
        for path, original, directory in reversed(self.entries):
            try:
                if not os.path.samestat(path.lstat(), original):
                    continue
                # Never recursively remove a destination: another process may
                # have added files to one of the directories we created.
                if directory:
                    path.rmdir()
                else:
                    path.unlink()
            except FileNotFoundError:
                pass
            except OSError as exc:
                print(f"警告：無法清理 {path}：{exc}", file=sys.stderr)


def run_git(directory, *args, allow_failure=False):
    # Do not let inherited Git settings redirect reads or writes to another
    # repository, skip discovery, or inject an init template or remote.
    env = {key: val for key, val in os.environ.items() if not key.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_DISCOVERY_ACROSS_FILESYSTEM="1", LC_ALL="C")
    result = subprocess.run(
        ["git", "-C", str(directory), *args], env=env,
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    if result.returncode and not allow_failure:
        raise CreationError(f"git {' '.join(args)} 失敗：{os.fsdecode(result.stderr).strip()}")
    return result


def git_path(directory, option):
    result = run_git(directory, "rev-parse", option)
    return Path(os.fsdecode(result.stdout.removesuffix(b"\n"))).resolve(strict=True)


def outside_git(directory):
    result = run_git(directory, "rev-parse", "--git-dir", allow_failure=True)
    if result.returncode == 0:
        raise CreationError(f"目標上層位於 Git repository 內：{directory}")
    if result.returncode != 128 or not result.stderr.startswith(b"fatal: not a git repository"):
        raise CreationError(f"無法確認目標上層的 Git 狀態：{os.fsdecode(result.stderr).strip()}")


def resolve_parent(path):
    """Resolve existing parents, keeping track of missing directory levels."""
    missing = []
    while True:
        try:
            path.lstat()
        except FileNotFoundError:
            if path == path.parent or path.name == "..":
                raise
            missing.append(path.name)
            path = path.parent
        else:
            break
    ancestor = path.resolve(strict=True)  # A dangling parent link is an error.
    if not ancestor.is_dir():
        raise CreationError(f"目標上層不是目錄：{ancestor}")
    return ancestor, ancestor.joinpath(*reversed(missing)), reversed(missing)


def target_is_missing(target):
    try:
        info = target.lstat()
    except FileNotFoundError:
        return True
    if not stat.S_ISDIR(info.st_mode) or target.resolve(strict=True) != target:
        raise CreationError(f"目標必須是目錄，不可為符號連結或其他檔案：{target}")
    if any(target.iterdir()):
        raise CreationError(f"目標目錄不是空的：{target}")
    return False


def prepared_setup(template, commit):
    setup = template / "SETUP.md"
    if not stat.S_ISREG(setup.lstat().st_mode):
        raise CreationError("範本 SETUP.md 必須是一般檔案。")
    text = setup.read_text(encoding="utf-8")
    if "status: uninitialized" not in text.splitlines():
        raise CreationError("範本 SETUP.md 缺少 status: uninitialized。")
    lines = text.splitlines(keepends=True)
    for label, value in (
        ("- 框架來源（URL@commit）：", commit),
        ("- 建立日期：", date.today().isoformat()),
        ("- Git root 驗證：", "通過（Git root 為本實例根目錄）"),
    ):
        matches = [i for i, line in enumerate(lines) if line.rstrip("\n") == label]
        if len(matches) != 1:
            raise CreationError(f"範本 SETUP.md 缺少唯一的空白欄位：{label}")
        i = matches[0]
        lines[i] = f"{label}{value}" + ("\n" if lines[i].endswith("\n") else "")
    return "".join(lines).encode("utf-8")


def copy_contents(source, destination, created, *, from_template=False, setup=None):
    for entry in source.iterdir():
        if from_template and entry.name.casefold() == ".git":
            continue
        path = destination / entry.name
        mode = entry.lstat().st_mode
        if stat.S_ISDIR(mode):
            created.mkdir(path)
            copy_contents(entry, path, created, from_template=from_template)
        elif stat.S_ISREG(mode):
            with created.open_file(path) as output:
                if setup is not None and entry.name == "SETUP.md":
                    output.write(setup)
                else:
                    with entry.open("rb") as input_file:
                        shutil.copyfileobj(input_file, output)
            shutil.copymode(entry, path)
        else:
            raise CreationError(f"不支援複製符號連結或特殊檔案：{entry}")


def create_home(argument):
    framework = Path(__file__).resolve().parent
    requested = Path.cwd() / Path(argument).expanduser()
    if not argument or not requested.name or requested.name == "..":
        raise CreationError("請指定新的或空的目標目錄。")
    ancestor, parent, missing = resolve_parent(requested.parent)
    target = parent / requested.name
    if target == framework or framework in target.parents:
        raise CreationError("目標不可位於框架 checkout 內。")
    target_is_missing(target)
    outside_git(ancestor)

    if git_path(framework, "--show-toplevel") != framework:
        raise CreationError("無法確認框架 checkout 的 Git root。")
    commit = run_git(framework, "rev-parse", "--verify", "HEAD^{commit}").stdout.decode("ascii").strip()
    template = framework / "instance-template"
    if not stat.S_ISDIR(template.lstat().st_mode):
        raise CreationError("instance-template 必須是實際目錄。")
    setup = prepared_setup(template, commit)

    created = CreatedPaths()
    complete = False
    try:
        current = ancestor
        for name in missing:
            current /= name
            created.mkdir(current)
        outside_git(parent)

        # Let Git write only to a private staging directory. An existing
        # destination is never passed to `git init`, even if it was empty.
        with tempfile.TemporaryDirectory(prefix=".create-home-", dir=parent) as temporary:
            staging = Path(temporary)
            run_git(staging, "init", "--template=")
            if parent.resolve(strict=True) != parent:
                raise CreationError("建立期間目標上層位置已變更。")
            if target_is_missing(target):
                created.mkdir(target)
            copy_contents(template, target, created, from_template=True, setup=setup)
            created.mkdir(target / ".git")
            copy_contents(staging / ".git", target / ".git", created)

            if (git_path(target, "--show-toplevel") != target
                    or git_path(target, "--absolute-git-dir") != target / ".git"):
                raise CreationError("新實例的 Git root 或 Git metadata 位置不符。")
            if run_git(target, "remote", "-v").stdout:
                raise CreationError("新實例不應含有 Git remote。")
        complete = True
    finally:
        if not complete:
            created.rollback()
    return target, commit


def main():
    parser = argparse.ArgumentParser(description="從 instance-template 建立獨立的 Home Repo。")
    parser.add_argument("target", metavar="TARGET", help="不存在或為空的目標目錄")
    args = parser.parse_args()
    try:
        target, commit = create_home(args.target)
    except KeyboardInterrupt:
        print("建立已中斷。", file=sys.stderr)
        return 130
    except (CreationError, OSError, ValueError, RuntimeError) as exc:
        print(f"建立失敗：{exc}", file=sys.stderr)
        return 1
    print(f"已建立 Home Repo：{target}（框架 commit：{commit}）")
    print("尚未初始化；請在新實例內依 guides/initialization.md 繼續。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
