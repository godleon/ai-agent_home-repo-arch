#!/usr/bin/env python3
"""Create an independent Home Repo from the adjacent instance-template."""

import argparse
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile


def destination(raw, template):
    path = Path(raw)
    if not raw or path.name in ("", ".."):
        raise ValueError("TARGET 必須是尚不存在的新目錄")
    # Resolve only ancestors, so a dangling symlink at TARGET still counts
    # as an existing entry rather than as permission to create its referent.
    parent = path.parent.resolve(strict=True)
    target = parent / path.name
    if any(part.casefold() == ".git" for part in (*path.parts, *target.parts)):
        raise ValueError("TARGET 不可位於 Git 的 .git 路徑中")
    if target == template or template in target.parents:
        raise ValueError("TARGET 不可位於 instance-template 內")
    try:
        target.lstat()
    except FileNotFoundError:
        return target
    raise FileExistsError(f"TARGET 已存在，不會覆寫：{target}")


def copy_template(source, target):
    for entry in source.iterdir():
        if entry.name.casefold() == ".git":
            raise ValueError(f"範本不可包含 Git 中繼資料：{entry}")
        info = entry.lstat()
        if stat.S_ISLNK(info.st_mode) or (
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise ValueError(f"範本不可包含連結：{entry}")
        output = target / entry.name
        if stat.S_ISDIR(info.st_mode):
            output.mkdir()
            copy_template(entry, output)
        elif stat.S_ISREG(info.st_mode):
            shutil.copy(entry, output)
        else:
            raise ValueError(f"範本包含不支援的檔案類型：{entry}")


def initialize(repo):
    # Ignore caller-supplied Git directories, indexes, configuration and
    # templates. No hooks, global filters or signing are needed to bootstrap.
    env = {key: value for key, value in os.environ.items()
           if not key.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_ATTR_NOSYSTEM="1")

    def git(*args):
        subprocess.run(["git", *args], cwd=repo, env=env, check=True,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)

    git("init", "--template=")
    git("symbolic-ref", "HEAD", "refs/heads/main")
    git("add", "--", ".")
    git("-c", "user.name=Home Repo", "-c", "user.email=home-repo@localhost",
        "commit", "--no-gpg-sign", "-m", "Initialize Home Repo")


def publish(repo, target):
    if os.name == "nt":
        # Windows rename fails if any destination entry already exists.
        repo.rename(target)
        return

    # POSIX rename can replace an existing empty directory. Reserve the
    # name exclusively first; rename may then replace only our empty slot.
    target.mkdir(mode=0o700)
    try:
        repo.replace(target)
    except (OSError, KeyboardInterrupt):
        try:
            target.rmdir()  # Never recursively remove anything at TARGET.
        except OSError:
            pass
        raise


def main():
    parser = argparse.ArgumentParser(
        description="從 instance-template 建立含初始提交的獨立 Home Repo。",
        epilog="TARGET 的父目錄須已存在；不會使用任何既有 TARGET（即使為空）。",
    )
    parser.add_argument("target", metavar="TARGET", help="要建立的新目錄")
    args = parser.parse_args()

    try:
        template = Path(__file__).resolve().with_name("instance-template")
        if template.is_symlink() or not template.is_dir():
            raise ValueError(f"找不到一般範本目錄：{template}")
        target = destination(args.target, template)
        with tempfile.TemporaryDirectory(prefix=".create-home-", dir=target.parent) as temp:
            repo = Path(temp) / "repo"
            repo.mkdir(mode=0o700)
            copy_template(template, repo)
            initialize(repo)
            publish(repo, target)
    except KeyboardInterrupt:
        print("create_home.py: 已中斷", file=sys.stderr)
        return 130
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f"create_home.py: {error}", file=sys.stderr)
        return 1
    print(f"已建立 Home Repo：{target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
