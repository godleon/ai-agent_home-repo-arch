#!/usr/bin/env python3
"""從同一個框架 checkout 的 instance-template 建立獨立的 Home Repo。"""

import argparse
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile


STARTER_FILES = {
    "AGENTS.md": """# Home Repo — agent 入口

這個 repository 是 owner 的工作基地。每次工作先讀本檔及 [MEMORY.md](MEMORY.md)。
需要跨 repository 工作時，查 [REPOS.md](REPOS.md)，並遵守各 repository 的本地指示。
共用 skills 放在 `.agents/skills/`；使用前先讀該 skill 的 `SKILL.md`。

- 只將 owner 已確認的內容寫成正式 Memory；語意修改依 [review 流程](guides/review.md)。
- 原始來源、摘要與 Wiki 結論分開存放，依 [來源指南](guides/sources.md) 和 [Wiki 指南](guides/wiki.md) 操作。
- 不把密碼、金鑰或未獲授權的資料寫進 Git。本機 commit 不代表同意同步；未獲 owner 授權不得 push。
- 框架與預載 skills 的出處和授權見 [ATTRIBUTION.md](ATTRIBUTION.md)。
""",
    "CLAUDE.md": "@AGENTS.md\n",
    "MEMORY.md": """# Memory

這裡是每次 session 先讀的索引。尚無 owner 已確認的記憶。
每則條目用一行，必要時加上 `[source: …]`、`[added: YYYY-MM-DD]`，並連到 `memory/` 中的詳細筆記。
""",
    "REPOS.md": """# Repository 索引

尚未登錄其他 repository。經 owner 確認後，記錄名稱、本機路徑及用途；不要把憑證放在這裡。
""",
    "guides/review.md": """# Review

Dreaming 或其他整理工作若要改變 Memory 的語意，先提出變更及理由，附上來源與可能的矛盾，等待 review。
新增或改變 Wiki 的有效結論，須提出引用及理由，經獨立 review 後才採納。不要靜默移除異議；未決事項保留為提案。
""",
    "guides/sources.md": """# 來源

- `sources/raw/`：在取得保存授權後才存放原始資料；保留原文，不就地改寫。新版另存，或引用可定位的外部版本。
- `sources/summaries/`：保存衍生摘要，標示原始來源、來源版本與日期；摘要不是原始事實。
- 引用敏感來源前先確認權限，不要把憑證或不宜進 Git 的原始資料放在這裡。
""",
    "guides/wiki.md": """# Wiki

從 [索引](../wiki/index.md) 導覽，並在 [日誌](../wiki/log.md) 按時間記錄採納的變更。
結論應連到來源及其版本，區分事實、推論與異議；依 [review 流程](review.md) 處理新結論或語意變更。
定期檢查失效引用、孤立頁與互相矛盾的說法。
""",
    "wiki/index.md": "# Wiki 索引\n\n尚無已採納的頁面。\n",
    "wiki/log.md": "# Wiki 日誌\n\n尚無已採納的變更。\n",
    ".gitignore": ".env\n.env.*\n__pycache__/\n",
    ".gitattributes": ".agents/skills/skill-creator/** whitespace=-trailing-space\n",
}


def copy_template(source, destination):
    """Copy dotfiles and preserve file modes, without following template links."""
    if not stat.S_ISDIR(source.lstat().st_mode):
        raise ValueError(f"範本不是實體目錄：{source}")
    destination.mkdir(mode=0o700)
    for entry in source.iterdir():
        mode = entry.lstat().st_mode
        output = destination / entry.name
        if entry.name.casefold() == ".git":
            raise ValueError(f"範本不能包含 Git metadata：{entry}")
        if stat.S_ISDIR(mode):
            copy_template(entry, output)
        elif stat.S_ISREG(mode):
            shutil.copy2(entry, output)
        else:
            raise ValueError(f"範本不能包含符號連結或特殊檔案：{entry}")


def add_starter_files(root):
    for name, content in STARTER_FILES.items():
        path = root / name
        if path.is_file():  # If the template provides a file, keep it verbatim.
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8", newline="\n") as file:
            file.write(content)


def initialize_git(root):
    # Inherited GIT_DIR, GIT_INDEX_FILE, etc. must never redirect writes into
    # another repository. Ignore external config and installed init templates.
    env = {key: value for key, value in os.environ.items()
           if not key.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)

    def git(*args):
        subprocess.run(["git", *args], cwd=root, env=env, check=True)

    git("init", "--quiet", "--template=")
    git("symbolic-ref", "HEAD", "refs/heads/main")
    git("add", "--all", "--", ".")
    git("-c", "user.name=Home Repo Bootstrap",
        "-c", "user.email=bootstrap@home-repo.invalid",
        "commit", "--quiet", "--no-gpg-sign", "-m", "Initialize Home Repo")


def publish(staged, target):
    if os.name == "nt":
        # On Windows rename refuses to replace any existing destination.
        staged.rename(target)
        return

    # POSIX rename can overwrite an empty directory. Claim the name first
    # with exclusive mkdir, then replace only that empty reservation.
    target.mkdir(mode=0o700)
    reservation = target.lstat()
    try:
        staged.replace(target)
    finally:
        # On failure, remove only our own empty reservation, never a tree.
        try:
            if os.path.samestat(reservation, target.lstat()):
                target.rmdir()
        except OSError:
            pass


def create_home(argument):
    template = Path(__file__).resolve().parent / "instance-template"
    requested = Path(argument).expanduser()
    if not argument or requested.name in ("", ".."):
        raise ValueError("TARGET 必須是尚不存在的目錄路徑")
    parent = requested.parent.resolve(strict=True)
    if not parent.is_dir():
        raise ValueError(f"TARGET 的上層路徑不是目錄：{parent}")
    target = parent / requested.name
    try:
        target.lstat()
    except FileNotFoundError:
        pass
    else:
        raise FileExistsError(f"TARGET 已存在，不會覆寫：{target}")
    if template == parent or template in parent.parents:
        raise ValueError("TARGET 不可位於 instance-template 內")

    # Do all fallible copying and Git setup away from the final path. Keeping
    # the staging directory under the same parent allows a final rename.
    with tempfile.TemporaryDirectory(prefix=".create-home-", dir=parent) as tmp:
        staged = Path(tmp) / "home"
        copy_template(template, staged)
        add_starter_files(staged)
        initialize_git(staged)
        publish(staged, target)
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", metavar="TARGET", help="尚不存在的目錄；上層目錄必須已存在")
    args = parser.parse_args()
    try:
        target = create_home(args.target)
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f"create_home.py: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("create_home.py: 已中斷", file=sys.stderr)
        return 130
    print(f"已建立 Home Repo：{target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
