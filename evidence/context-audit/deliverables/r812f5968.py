#!/usr/bin/env python3
"""Create an independent, uninitialized Home Repo from instance-template."""

import argparse
from contextlib import ExitStack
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


class Git:
    def __init__(self):
        executable = shutil.which("git")
        if executable is None:
            raise CreationError("找不到 Git；請先安裝 Git。")
        self.executable = os.path.abspath(executable)
        # Do not inherit a different work tree, Git directory, template or config.
        self.env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        self.env.update(LC_ALL="C", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                        GIT_DISCOVERY_ACROSS_FILESYSTEM="1")

    def probe(self, cwd, *args):
        return subprocess.run([self.executable, *args], cwd=cwd, env=self.env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    @staticmethod
    def checked(result, cwd, command):
        if result.returncode:
            detail = os.fsdecode(result.stderr).strip() or f"exit {result.returncode}"
            raise CreationError(f"git {command} 在 {cwd} 失敗：{detail}")
        return result.stdout

    def run(self, cwd, *args):
        return self.checked(self.probe(cwd, *args), cwd, args[0])

    def require_outside_repo(self, directory):
        result = self.probe(directory, "rev-parse", "--git-dir")
        if result.returncode == 0:
            raise CreationError(f"目標的上層位於既有 Git repository：{directory}")
        # Discovery failures other than 'no repository' are not permission to write.
        if result.returncode != 128 or not result.stderr.startswith(
            b"fatal: not a git repository (or any of the parent directories): .git"
        ):
            self.checked(result, directory, "rev-parse --git-dir")

    def root(self, directory):
        output = os.fsdecode(self.run(directory, "rev-parse", "--show-toplevel"))
        return Path(output[:-1] if output.endswith("\n") else output).resolve(strict=True)


def target_state(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISDIR(info.st_mode):
        raise CreationError(f"目標必須是實體目錄，不可為檔案或符號連結：{path}")
    if any(path.iterdir()):
        raise CreationError(f"目標目錄不是空的：{path}")
    return identity(info)


def identity(info):
    return info.st_dev, info.st_ino


def remove_created(path, original, is_dir):
    try:
        if identity(path.lstat()) != original:
            return
        # Never recursively remove anything from the destination. In particular,
        # leave directories alone if another process added files to them.
        if is_dir:
            path.rmdir()
        else:
            path.unlink()
    except FileNotFoundError:
        pass
    except OSError as exc:
        print(f"create_home.py: 無法清理 {path}：{exc}", file=sys.stderr)


def make_directory(path, undo):
    path.mkdir()
    if undo is not None:
        undo.callback(remove_created, path, identity(path.lstat()), True)


def copy_contents(source, destination, undo=None, *, template=False):
    for item in source.iterdir():
        if template and item.name.casefold() == ".git":
            continue
        output = destination / item.name
        mode = item.lstat().st_mode
        if stat.S_ISDIR(mode):
            make_directory(output, undo)
            copy_contents(item, output, undo, template=template)
        elif stat.S_ISREG(mode):
            with item.open("rb") as reader, output.open("xb") as writer:
                if undo is not None:
                    undo.callback(remove_created, output, identity(os.fstat(writer.fileno())), False)
                shutil.copyfileobj(reader, writer)
            # Retain executable bits without copying privileges or widening access
            # beyond the permissions used for the new file.
            access = stat.S_IMODE(output.stat().st_mode)
            output.chmod((access & mode & 0o666) | ((access >> 2) & mode & 0o111))
        else:
            raise CreationError(f"範本含符號連結或非一般檔案：{item}")


def record_setup(setup, commit):
    text = setup.read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)
    if sum(line.rstrip("\n") == "status: uninitialized" for line in lines) != 1:
        raise CreationError("範本 SETUP.md 必須標為 status: uninitialized。")
    fields = {
        "- 框架來源（URL@commit）：": commit,
        "- 建立日期：": date.today().isoformat(),
        "- Git root 驗證：": "通過（Git top-level 等於實例目錄）",
    }
    for key, value in fields.items():
        matches = [i for i, line in enumerate(lines) if line.rstrip("\n") == key]
        if len(matches) != 1:
            raise CreationError(f"範本 SETUP.md 缺少唯一的空白欄位：{key}")
        i = matches[0]
        lines[i] = f"{key}{value}" + ("\n" if lines[i].endswith("\n") else "")
    setup.write_text("".join(lines), encoding="utf-8")


def create_home(argument):
    framework = Path(__file__).resolve().parent
    requested = Path(argument).expanduser()
    if requested.is_symlink():
        raise CreationError(f"目標不可為符號連結：{requested}")
    target = requested.resolve()
    if target == framework or framework in target.parents:
        raise CreationError(f"目標不可位於框架 checkout 內：{target}")
    original_target = target_state(target)

    template = framework / "instance-template"
    if not stat.S_ISDIR(template.lstat().st_mode):
        raise CreationError("instance-template 必須是實體目錄。")
    git = Git()
    if git.root(framework) != framework:
        raise CreationError("create_home.py 必須位於框架 checkout 的 Git root。")
    commit = git.run(framework, "rev-parse", "--verify", "HEAD^{commit}").decode("ascii").strip()

    ancestor = target.parent
    missing = []
    while not ancestor.exists():
        missing.append(ancestor)
        ancestor = ancestor.parent
    git.require_outside_repo(ancestor)

    with ExitStack() as undo:
        for directory in reversed(missing):
            make_directory(directory, undo)
        git.require_outside_repo(target.parent)
        with tempfile.TemporaryDirectory(prefix=".create-home-", dir=target.parent) as staging:
            staged = Path(staging)
            copy_contents(template, staged, template=True)
            git.run(staged, "init", "--quiet", "--template=")
            record_setup(staged / "SETUP.md", commit)

            # Check again after staging; publish with exclusive creates so an
            # unexpected destination file is never overwritten.
            git.require_outside_repo(target.parent)
            if target_state(target) != original_target:
                raise CreationError(f"建立期間目標已變更：{target}")
            if original_target is None:
                make_directory(target, undo)
            copy_contents(staged, target, undo)
            if git.root(target) != target:
                raise CreationError(f"Git top-level 不是目標目錄：{target}")
            if git.run(target, "remote", "-v"):
                raise CreationError("新實例不應有任何 Git remote。")
        undo.pop_all()
    return target


def main():
    parser = argparse.ArgumentParser(description="從 instance-template 建立獨立的 Home Repo。")
    parser.add_argument("TARGET", help="不存在或為空的目標目錄")
    args = parser.parse_args()
    if not args.TARGET:
        parser.error("TARGET 不可為空字串。")
    try:
        target = create_home(args.TARGET)
    except (CreationError, OSError, ValueError, RuntimeError) as exc:
        print(f"create_home.py: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("create_home.py: 已中斷。", file=sys.stderr)
        return 130
    print(f"已建立 Home Repo：{target}\n下一步：在新目錄依 guides/initialization.md 初始化。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
