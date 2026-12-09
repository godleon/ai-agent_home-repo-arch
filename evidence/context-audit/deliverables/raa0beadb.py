#!/usr/bin/env python3
"""Create an uninitialized Home Repo from the adjacent instance-template."""

import argparse
from datetime import date
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile


class CreateError(Exception):
    pass


def git_environment():
    # Do not inherit a caller's worktree, object store, config or init template.
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(
        LC_ALL="C",
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_DISCOVERY_ACROSS_FILESYSTEM="1",
    )
    return env


def git(directory, env, *args, allow_no_repo=False):
    result = subprocess.run(
        ["git", "-C", str(directory), *args],
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if result.returncode == 0:
        return result.stdout
    if (allow_no_repo and result.returncode == 128
            and result.stderr.startswith(b"fatal: not a git repository ")):
        return None
    detail = result.stderr.decode(errors="replace").strip()
    raise CreateError(f"git {' '.join(args)} 失敗（{result.returncode}）：{detail}")


def git_root(directory, env):
    output = git(directory, env, "rev-parse", "--show-toplevel")
    return Path(os.fsdecode(output.rstrip(b"\n") if os.name == "nt" else output[:-1])).resolve(strict=True)


def entry_stat(path):
    try:
        return path.lstat()
    except FileNotFoundError:
        return None


def empty_target(path):
    info = entry_stat(path)
    if info is None:
        return None
    if not stat.S_ISDIR(info.st_mode) or path.resolve(strict=True) != path:
        raise CreateError(f"目標不是一般目錄（不接受符號連結）：{path}")
    if any(path.iterdir()):
        raise CreateError(f"目標目錄非空：{path}")
    return info


def outside_git(directory, env):
    # Also stop at broken .git markers instead of mistaking them for no repo.
    for ancestor in (directory, *directory.parents):
        if entry_stat(ancestor / ".git") is not None:
            raise CreateError(f"目標的上層位於 Git repository 內：{ancestor}")
    if git(directory, env, "rev-parse", "--git-dir", allow_no_repo=True) is not None:
        raise CreateError(f"目標的上層位於 Git repository 內：{directory}")


def setup_contents(path, commit):
    info = entry_stat(path)
    if info is None or not stat.S_ISREG(info.st_mode):
        raise CreateError("範本缺少一般檔案 SETUP.md")
    lines = path.read_text(encoding="utf-8").split("\n")
    if [line for line in lines if line.startswith("status:")] != ["status: uninitialized"]:
        raise CreateError("範本 SETUP.md 的狀態必須是 uninitialized")
    for label, value in (
        ("框架來源（URL@commit）", commit),
        ("建立日期", date.today().isoformat()),
        ("Git root 驗證", "已驗證（等於實例根目錄）"),
    ):
        field = f"- {label}："
        if lines.count(field) != 1:
            raise CreateError(f"範本 SETUP.md 缺少唯一的空白欄位：{label}")
        lines[lines.index(field)] = f"{field}{value}"
    return "\n".join(lines).encode("utf-8")


class NewEntries:
    """Publish with exclusive creation; roll back only entries we created."""

    def __init__(self):
        self.entries = []

    def mkdir(self, path):
        path.mkdir()
        self.entries.append((path, path.lstat(), True))

    def copy_file(self, source, destination, contents):
        with destination.open("xb") as output:
            self.entries.append((destination, os.fstat(output.fileno()), False))
            if contents is None:
                with source.open("rb") as input_file:
                    shutil.copyfileobj(input_file, output)
            else:
                output.write(contents)
        shutil.copymode(source, destination)

    def copy_tree(self, source, destination, setup=None):
        for item in source.iterdir():
            if item.name.casefold() == ".git":
                continue
            output = destination / item.name
            mode = item.lstat().st_mode
            if stat.S_ISDIR(mode) and item.resolve(strict=True) == item:
                self.mkdir(output)
                self.copy_tree(item, output)
            elif stat.S_ISREG(mode):
                self.copy_file(item, output, setup if item.name == "SETUP.md" else None)
            else:
                raise CreateError(f"不支援範本中的符號連結或特殊檔案：{item}")

    def rollback(self):
        for path, original, is_directory in reversed(self.entries):
            try:
                if path.parent.resolve(strict=True) != path.parent:
                    continue
                current = entry_stat(path)
                if current is None or not os.path.samestat(current, original):
                    continue
                if is_directory:
                    path.rmdir()  # Never remove files added by another process.
                else:
                    path.unlink()
            except FileNotFoundError:
                pass
            except (OSError, RuntimeError) as error:
                print(f"無法清理 {path}：{error}", file=sys.stderr)


def create_home(argument):
    if not argument:
        raise CreateError("TARGET 不可為空")
    framework = Path(__file__).resolve().parent
    template = framework / "instance-template"
    requested = Path(argument).expanduser()
    # Resolve symlinked parents, but inspect the destination itself without
    # following a symlink (including a dangling one).
    target = requested.parent.resolve() / requested.name
    if target.is_symlink():
        raise CreateError(f"目標不可為符號連結：{target}")
    target = target.resolve()
    if target == framework or framework in target.parents:
        raise CreateError("目標必須位於框架 checkout 之外")
    original = empty_target(target)

    ancestor = target.parent
    missing = []
    while entry_stat(ancestor) is None:
        missing.append(ancestor)
        ancestor = ancestor.parent
    if not ancestor.is_dir():
        raise CreateError(f"目標的上層不是目錄：{ancestor}")

    env = git_environment()
    outside_git(ancestor, env)
    if git_root(framework, env) != framework:
        raise CreateError("create_home.py 必須放在框架 Git checkout 的根目錄")
    commit = git(framework, env, "rev-parse", "--verify", "HEAD^{commit}").decode("ascii").strip()
    if not template.is_dir() or template.is_symlink():
        raise CreateError("找不到一般目錄 instance-template")
    setup = setup_contents(template / "SETUP.md", commit)

    written = NewEntries()
    try:
        # Git writes only into private staging. Even a failed init cannot leave
        # a half-initialized .git in the destination.
        with tempfile.TemporaryDirectory(prefix="create-home-") as staging:
            stage = Path(staging).resolve(strict=True)
            git(stage, env, "init", "--template=")
            for parent in reversed(missing):
                written.mkdir(parent)
            if target.parent.resolve(strict=True) != target.parent:
                raise CreateError("目標的上層已變更")
            outside_git(target.parent, env)
            if original is None:
                written.mkdir(target)
            else:
                current = empty_target(target)
                if current is None or not os.path.samestat(current, original):
                    raise CreateError("目標目錄已變更")
            written.copy_tree(template, target, setup=setup)
            written.mkdir(target / ".git")
            written.copy_tree(stage / ".git", target / ".git")
            if git_root(target, env) != target:
                raise CreateError("新實例的 Git root 不等於目標目錄")
            if git(target, env, "remote", "-v"):
                raise CreateError("新實例不應有 Git remote")
    except BaseException:
        written.rollback()
        raise
    return target


def main():
    parser = argparse.ArgumentParser(description="從 instance-template 建立獨立的 Home Repo。")
    parser.add_argument("target", metavar="TARGET", help="不存在或為空的目標目錄")
    args = parser.parse_args()
    try:
        target = create_home(args.target)
    except KeyboardInterrupt:
        print("建立已中斷。", file=sys.stderr)
        return 130
    except (CreateError, OSError, RuntimeError, ValueError) as error:
        print(f"建立失敗：{error}", file=sys.stderr)
        return 1
    print(f"已建立 Home Repo：{target}")
    print("尚未初始化；請在新目錄依 guides/initialization.md 繼續。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
