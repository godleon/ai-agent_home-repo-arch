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


def git(*args, cwd):
    # Repository selectors from the caller's environment must not redirect these reads.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True)


def read(root, rel):
    with open(os.path.join(root, rel), encoding="utf-8") as f:
        return f.read()


def field(text, label):
    m = re.search(r"^- " + re.escape(label) + r"[^：\n]*：(.*)$", text, re.M)
    return None if m is None else m.group(1).strip()


def section(text, heading):
    m = re.search(r"^## " + re.escape(heading) + r"\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    return "" if m is None else m.group(1)


def status(text):
    m = re.search(r"^status: (\S+)$", text, re.M)
    return None if m is None else m.group(1)


def check_mode(root):
    top = git("rev-parse", "--show-toplevel", cwd=root)
    if top.returncode == 0 and os.path.realpath(top.stdout.strip()) == os.path.realpath(root):
        return "instance"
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
        meta = dict(re.findall(r"^(\w[\w-]*):\s*(.*)$", m.group(1), re.M)) if m else {}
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


def check_state(root, mode, errors):
    setup, state = read(root, "SETUP.md"), read(root, "maintenance/state.md")
    setup_status, state_status = status(setup), status(state)
    if setup_status not in SETUP_STATUSES:
        errors.append(f"SETUP.md: status {setup_status!r} not in {sorted(SETUP_STATUSES)}")
    if state_status not in MAINTENANCE_STATUSES:
        errors.append(f"maintenance/state.md: status {state_status!r} not in {sorted(MAINTENANCE_STATUSES)}")
    approved = field(setup, "核可 remote") or ""
    if mode == "template":
        if setup_status != "uninitialized" or state_status != "not-enabled" or approved != "none":
            errors.append("template must stay uninitialized, not-enabled, with 核可 remote none")
        return
    if setup_status == "initialized":
        result = git("remote", "-v", cwd=root)
        if result.returncode:
            errors.append("cannot verify Git remotes")
        approved_urls = approved.split()
        for line in result.stdout.splitlines():
            _, tab, target = line.partition("\t")
            url = target.rpartition(" ")[0]
            if not tab or not url or approved == "none" or url not in approved_urls:
                errors.append("Git remote is not the SETUP.md 核可 remote")
        empty = re.findall(r"^- ([^：\n]+)：[ \t]*$", section(setup, "用途訪談"), re.M)
        if not field(setup, "Git root 驗證"):
            empty.append("Git root 驗證")
        if empty:
            errors.append(f"SETUP.md: initialized but empty fields (write 未決定 if undecided): {empty}")
    if state_status == "enabled":
        empty = re.findall(r"^- ([^：\n]+)：[ \t]*$", section(state, "授權"), re.M)
        if empty:
            errors.append(f"maintenance/state.md: enabled but authorization fields empty: {empty}")


def main():
    root = os.path.realpath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), ".."))
    errors = []
    mode = check_mode(root)
    for check in (check_skills, check_links, check_pinned):
        check(root, errors)
    check_state(root, mode, errors)
    print(f"mode: {mode} ({'Git root' if mode == 'instance' else 'not a Git root: template, do not write'})")
    for e in errors:
        print(f"FAIL {e}")
    print("OK" if not errors else f"{len(errors)} failure(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
