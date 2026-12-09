#!/usr/bin/env python3
"""Create a standalone Home Repo from the adjacent instance-template."""

import argparse
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys


# Supply entry points for the bundled template without replacing any entry
# points a newer template might already provide.
DEFAULT_FILES = {
    "AGENTS.md": """# Home Repo — agent 入口

這裡是 owner 的工作基地。每個 session 先讀 [MEMORY.md](MEMORY.md)；需要跨 repo 工作時查 [REPOS.md](REPOS.md)，不要把其他 repo 的內容複製到這裡當成原始資料。

- Skills 位於 `.agents/skills/`；按需讀取各 skill 的 `SKILL.md`。
- 只有 owner 確認的內容才寫入 Memory。不要記錄密碼、憑證或其他秘密。
- Wiki 從 [索引](wiki/index.md) 開始；整理來源及改動結論時，依 [來源](guides/sources.md)、[Wiki](guides/wiki.md) 與 [審查](guides/review.md) 指引。
- 本機 commit 不等於授權推送；同步到遠端前另行取得授權。
- 框架與預載內容的出處及授權見 [ATTRIBUTION.md](ATTRIBUTION.md)。
""",
    "CLAUDE.md": "@AGENTS.md\n",
    "MEMORY.md": """# Memory

目前沒有 owner 已確認的記憶。確認後一行一則；可附 `[source: …]`、`[added: YYYY-MM-DD]` 並用 `[[path]]` 指向細節。詳細記錄放在 `memory/`。
""",
    "REPOS.md": """# Repositories

目前未登錄其他 repositories。新增時記下名稱、路徑或 URL，以及用途；不要放入憑證。
""",
    "wiki/index.md": """# Wiki 索引

目前沒有 Wiki 條目。新增時在此加入連結，並更新 [變更紀錄](log.md)。
""",
    "wiki/log.md": """# Wiki 變更紀錄

目前沒有變更。記錄日期、涉及的條目、來源及審查結果。
""",
    "guides/sources.md": """# 來源

原始來源放在 `sources/raw/`，保留原貌。摘要另放在 `sources/summaries/`，標明來源、版本或取用日期，並區分原文、摘要與推論。
""",
    "guides/wiki.md": """# Wiki

依 [索引](../wiki/index.md) 查找條目，回答時引用原始來源。整理新來源時為條目標明來源及版本，保留矛盾和異議。新增或改變有效結論前，先走 [審查](review.md)；採納後更新索引與變更紀錄。
""",
    "guides/review.md": """# 審查

Memory 的語意變更（含定期整理）及 Wiki 結論的新增或變更，先提出差異、依據與未決問題，經獨立審查後才採納。Memory 只寫入 owner 已確認的內容；尚有歧見時保留原狀並記錄異議。
""",
}


def copy_template(source, destination):
    """Copy the template without following links or importing Git metadata."""
    for entry in source.iterdir():
        mode = entry.lstat().st_mode
        output = destination / entry.name
        if entry.name.casefold() == ".git":
            raise ValueError(f"範本不應含有 Git metadata：{entry}")
        if stat.S_ISDIR(mode):
            output.mkdir()
            copy_template(entry, output)
        elif stat.S_ISREG(mode):
            # Exclusive writes also prevent filename collisions on filesystems
            # whose case-sensitivity differs from the source filesystem's.
            with entry.open("rb") as src, output.open("xb") as dst:
                shutil.copyfileobj(src, dst)
            shutil.copystat(entry, output)
        else:
            raise ValueError(f"範本僅支援普通檔案與目錄：{entry}")


def add_entry_points(target):
    for name, content in DEFAULT_FILES.items():
        path = target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_file():
            continue
        with path.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(content)


def init_git(target, git):
    # Do not inherit repository paths, index paths, config injections, author
    # overrides, or templates/hooks from the caller's Git environment.
    env = {key: value for key, value in os.environ.items()
           if not key.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_ATTR_NOSYSTEM="1")
    command = [git, "-c", "core.autocrlf=false",
               "-c", f"core.attributesFile={os.devnull}"]

    def run(*args):
        subprocess.run([*command, *args], cwd=target, env=env, check=True)

    run("init", "--quiet", "--template=", ".")
    # Pin all subsequent commands to the new repo, never an ancestor repo.
    command += ["--git-dir=.git", "--work-tree=."]
    run("symbolic-ref", "HEAD", "refs/heads/main")
    run("add", "--all", "--force", "--", ".")
    run("-c", "user.name=Home Repo Bootstrap",
        "-c", "user.email=bootstrap@home-repo.invalid",
        "commit", "--quiet", "--no-gpg-sign", "-m", "Initialize Home Repo")


def create_home(requested):
    template = Path(__file__).resolve().parent / "instance-template"
    if not stat.S_ISDIR(template.lstat().st_mode):
        raise ValueError(f"範本不是普通目錄：{template}")
    if requested.name in ("", ".."):
        raise ValueError("TARGET 必須指定一個尚不存在的目錄")
    # Resolve the parent, not the final component. mkdir then rejects even a
    # dangling symlink at TARGET, and prevents a check-then-create overwrite.
    target = requested.parent.resolve(strict=True) / requested.name
    if target == template or template in target.parents:
        raise ValueError("TARGET 不可位於 instance-template 內")
    git = shutil.which("git")
    if git is None:
        raise ValueError("找不到 Git；請先安裝 Git 並加入 PATH")

    target.mkdir()
    created = target.lstat()
    complete = False
    try:
        copy_template(template, target)
        add_entry_points(target)
        init_git(target, os.path.abspath(git))
        complete = True
    finally:
        if not complete:
            try:
                # Never clean up a pre-existing target or a replacement for
                # the directory this invocation created.
                if os.path.samestat(created, target.lstat()):
                    shutil.rmtree(target)
            except FileNotFoundError:
                pass
            except OSError as exc:
                print(f"create_home.py: 無法清理 {target}：{exc}", file=sys.stderr)
    return target


def main():
    parser = argparse.ArgumentParser(
        description="從 instance-template 建立含初始 commit 的獨立 Home Repo。")
    parser.add_argument("target", metavar="TARGET", type=Path,
                        help="新目錄的路徑；父目錄須已存在，目標不得已存在")
    args = parser.parse_args()
    try:
        target = create_home(args.target)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"create_home.py: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("create_home.py: 已取消", file=sys.stderr)
        return 130
    print(f"已建立 Home Repo：{target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
