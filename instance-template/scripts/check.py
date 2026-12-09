#!/usr/bin/env python3
"""Offline consistency checks for a Home Repo instance or the framework template.

Usage: python3 scripts/check.py [ROOT]   (ROOT defaults to this script's parent directory)
Exit 0 when every check passes, 1 otherwise. Reads files and runs read-only git commands.
"""
import os
import re
import subprocess
import sys

SETUP_STATUSES = {"uninitialized", "initialized"}
MAINTENANCE_STATUSES = {"not-enabled", "enabled", "paused"}
LINK_RE = re.compile(r"\]\(([^)\s]+)\)")
ROW_RE = re.compile(r"^\|\s*`([^`]+)`\s*\|\s*`([0-9a-f]{40})`\s*\|\s*([^|]+?)\s*\|\s*$")
# Required "- label：value" fields per section; each section and each field must appear exactly once.
SETUP_FIELDS = {
    "實例": ["框架來源（URL@commit）", "建立日期", "Git root 驗證", "核可 remote",
             "同步授權（可 push 的 remote／branch、時機）"],
    "用途訪談": ["主要用途", "可保存的資料", "不可保存的資料（含 no-save 類別）",
                 "操作邊界（可修改／不可修改的範圍、外部寫入）", "主要任務", "成本與延遲偏好",
                 "同步需求", "外部專案根目錄（位置檢查結果）", "維護需求"],
}
STATE_FIELDS = {
    "授權": ["同意日期與方式", "頻率", "時區", "Harness、model、effort（含證據層級）",
             "每次預算（檔案數、bytes、token 或費用上限）", "可處理的資料範圍", "排除範圍",
             "可自動修改的類型", "本機 commit", "同步（push）",
             "排程模式（native／os-scheduler／session-due-check）", "排程識別與設定位置"],
}
UNDECIDED = "未決定"


def git(*args, cwd):
    # Repository selectors from the caller's environment must not redirect these reads.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True)


def read(root, rel):
    with open(os.path.join(root, rel), encoding="utf-8") as f:
        return f.read()


def section(text, heading):
    m = re.search(r"^## " + re.escape(heading) + r"\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    return "" if m is None else m.group(1)


def status(text, rel, errors):
    # Count every status declaration first, so a malformed duplicate cannot hide.
    found = re.findall(r"^status:.*$", text, re.M)
    if len(found) != 1:
        errors.append(f"{rel}: status line appears {len(found)} times")
        return None
    m = re.fullmatch(r"status: (\S+)[ \t]*", found[0])
    if m is None:
        errors.append(f"{rel}: malformed status line")
        return None
    return m.group(1)


def fields(text, rel, spec, errors):
    """Return {label: value} of the required fields; a missing or duplicated section or field is an error."""
    values = {}
    for heading, labels in spec.items():
        parts = re.split(r"^## " + re.escape(heading) + r"[ \t]*\n", text, flags=re.M)
        if len(parts) != 2:
            errors.append(f"{rel}: section {heading} appears {len(parts) - 1} times")
            continue
        body = re.split(r"^## ", parts[1], maxsplit=1, flags=re.M)[0]
        found = re.findall(r"^- ([^：\n]+)：(.*)$", body, re.M)
        for label in labels:
            hits = [value.strip() for name, value in found if name.strip() == label]
            if len(hits) == 1:
                values[label] = hits[0]
            else:
                errors.append(f"{rel}: field {label} appears {len(hits)} times in {heading}")
    return values


def check_mode(root, errors):
    try:
        top = git("rev-parse", "--show-toplevel", cwd=root)
    except OSError as e:
        errors.append(f"cannot run git: {e}")
        return "unknown"
    if top.returncode == 0 and top.stdout == root + "\n":
        return "instance"
    if top.returncode != 0 and os.path.lexists(os.path.join(root, ".git")):
        # Unreadable Git metadata must not be mistaken for the template.
        errors.append(f"cannot read Git metadata: {top.stderr.strip()}")
        return "unknown"
    return "template"


def check_skills(root, errors):
    base = os.path.join(root, ".agents", "skills")
    for name in sorted(os.listdir(base)):
        rel = f".agents/skills/{name}/SKILL.md"
        if not os.path.isfile(os.path.join(root, rel)):
            errors.append(f"{rel}: missing")
            continue
        text = read(root, rel)
        m = re.match(r"---\n(.*?)\n---\n", text, re.S)
        meta = dict(re.findall(r"^(\w[\w-]*):[ \t]*(.*)$", m.group(1), re.M)) if m else {}
        if meta.get("name") != name:
            errors.append(f"{rel}: frontmatter name {meta.get('name')!r} != directory {name!r}")
        if not meta.get("description", "").strip():
            errors.append(f"{rel}: frontmatter description is empty")


def markdown_files(root):
    for rel in sorted(os.listdir(root)):
        if rel.endswith(".md"):
            yield rel
    for top in ("guides", "adapters", ".agents/skills"):
        for dirpath, _, files in os.walk(os.path.join(root, top)):
            for f in sorted(files):
                if f.endswith(".md"):
                    yield os.path.relpath(os.path.join(dirpath, f), root)


def check_links(root, errors):
    for rel in markdown_files(root):
        in_fence = False
        for no, line in enumerate(read(root, rel).splitlines(), 1):
            if line.lstrip().startswith("```"):
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            for target in LINK_RE.findall(re.sub(r"`[^`]*`", "", line)):
                path = target.split("#", 1)[0]
                if not path or re.match(r"^[a-z][a-z0-9+.-]*:", path):
                    continue
                if not os.path.exists(os.path.normpath(os.path.join(root, os.path.dirname(rel), path))):
                    errors.append(f"{rel}:{no}: broken link {target}")


def strip_preamble(text):
    # Locally inserted section: from "## 本實例適配" up to the next top-level "# " heading.
    lines = text.splitlines(keepends=True)
    start = next(i for i, l in enumerate(lines) if l.startswith("## 本實例適配"))
    end = next(i for i in range(start + 1, len(lines)) if lines[i].startswith("# "))
    return "".join(lines[:start] + lines[end:])


def blob_id(data, root):
    r = subprocess.run(["git", "hash-object", "--stdin"], input=data, cwd=root, capture_output=True)
    return r.stdout.decode().strip()


def check_pinned(root, errors):
    attribution = read(root, "ATTRIBUTION.md")
    rows = [ROW_RE.match(l).groups() for l in attribution.splitlines() if ROW_RE.match(l)]
    skills = os.path.join(root, ".agents", "skills")
    listed = {path for path, _, _ in rows}
    for path, blob, state in rows:
        full = os.path.join(skills, path)
        if not os.path.isfile(full):
            errors.append(f"ATTRIBUTION.md: listed file .agents/skills/{path} is missing")
            continue
        with open(full, "rb") as f:
            data = f.read()
        if "插入前言" in state:
            try:
                data = strip_preamble(data.decode("utf-8")).encode("utf-8")
            except StopIteration:
                errors.append(f".agents/skills/{path}: local preamble section not found")
                continue
        elif not state.startswith("原文"):
            continue
        if blob_id(data, root) != blob:
            errors.append(f".agents/skills/{path}: content differs from upstream blob {blob}")
    pinned_dirs = sorted({p.split("/", 1)[0] for p in listed})
    for d in pinned_dirs:
        for dirpath, _, files in os.walk(os.path.join(skills, d)):
            for f in files:
                rel = os.path.relpath(os.path.join(dirpath, f), skills)
                if rel not in listed:
                    errors.append(f".agents/skills/{rel}: not listed in ATTRIBUTION.md file table")

    # Pinned refs: ATTRIBUTION skill table vs EXTENSIONS.md preloaded table vs skill directories.
    refs, last = {}, None
    for name, ref in re.findall(r"^\| `([\w-]+)` \| [^|]+ \| (`[0-9a-f]{40}`|同上) \|", attribution, re.M):
        last = ref if ref != "同上" else last
        refs[name] = last.strip("`")
    preloaded = dict(re.findall(r"^\| `([\w-]+)` \| skill \| [^|]+ \| `([0-9a-f]{40})` \|",
                                section(read(root, "EXTENSIONS.md"), "預載（隨範本 bundled）"), re.M))
    if not (set(refs) == set(preloaded) == set(pinned_dirs)):
        errors.append(f"preloaded skill lists differ: ATTRIBUTION {sorted(refs)}, "
                      f"EXTENSIONS {sorted(preloaded)}, file table {pinned_dirs}")
    for name in sorted(set(refs) & set(preloaded)):
        if refs[name] != preloaded[name]:
            errors.append(f"{name}: ATTRIBUTION ref {refs[name]} != EXTENSIONS ref {preloaded[name]}")


def remote_urls(root, errors):
    """Yield (name, url) for every fetch and push URL; one URL per line keeps spaces intact."""
    names = git("remote", cwd=root)
    if names.returncode:
        errors.append("cannot verify Git remotes")
        return
    for name in names.stdout.split():
        for extra in ([], ["--push"]):
            r = git("remote", "get-url", "--all", *extra, name, cwd=root)
            if r.returncode:
                errors.append(f"cannot verify Git remote {name}")
            for url in r.stdout.splitlines():
                yield name, url


def check_state(root, mode, errors):
    setup, state = read(root, "SETUP.md"), read(root, "maintenance/state.md")
    setup_status = status(setup, "SETUP.md", errors)
    state_status = status(state, "maintenance/state.md", errors)
    setup_values = fields(setup, "SETUP.md", SETUP_FIELDS, errors)
    state_values = fields(state, "maintenance/state.md", STATE_FIELDS, errors)
    if setup_status is not None and setup_status not in SETUP_STATUSES:
        errors.append(f"SETUP.md: status {setup_status!r} not in {sorted(SETUP_STATUSES)}")
    if state_status is not None and state_status not in MAINTENANCE_STATUSES:
        errors.append(f"maintenance/state.md: status {state_status!r} not in {sorted(MAINTENANCE_STATUSES)}")
    approved = setup_values.get("核可 remote")
    if mode == "template":
        if setup_status != "uninitialized" or state_status != "not-enabled" or approved != "none":
            errors.append("template must stay uninitialized, not-enabled, with 核可 remote none")
        return
    if mode != "instance":
        return
    # 核可 remote: `none`, or URLs separated by spaces; a URL that contains spaces is wrapped in backticks.
    approved_urls = set()
    if approved and approved != "none":
        # A quoted token is one address even when it contains spaces.
        tokens = re.findall(r"`[^`]+`|[^`\s]+", approved)
        if re.fullmatch(r"(?:`[^`]+`|[^`\s]+)(?:\s+(?:`[^`]+`|[^`\s]+))*", approved):
            approved_urls.update(token.strip("`") for token in tokens)
        else:
            errors.append("malformed SETUP.md 核可 remote list")
    for name, url in remote_urls(root, errors):
        if url not in approved_urls:
            # Name only: a URL may embed credentials.
            errors.append(f"Git remote is not the SETUP.md 核可 remote: {name}")
    if setup_status == "initialized":
        empty = [l for l in SETUP_FIELDS["用途訪談"] + ["Git root 驗證"] if setup_values.get(l) == ""]
        if empty:
            errors.append(f"SETUP.md: initialized but empty fields (write 未決定 if undecided): {empty}")
    if state_status == "enabled":
        missing = [l for l in STATE_FIELDS["授權"] if l in state_values and (not state_values[l] or UNDECIDED in state_values[l])]
        if missing:
            errors.append(f"maintenance/state.md: enabled but authorization fields empty or 未決定: {missing}")


def main():
    root = os.path.realpath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), ".."))
    errors = []
    mode = check_mode(root, errors)
    for check in (check_skills, check_links, check_pinned):
        check(root, errors)
    check_state(root, mode, errors)
    note = {"instance": "Git root", "template": "not a Git root: template, do not write",
            "unknown": "Git root cannot be verified: do not write"}[mode]
    print(f"mode: {mode} ({note})")
    for e in errors:
        print(f"FAIL {e}")
    print("OK" if not errors else f"{len(errors)} failure(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
