"""Black-box probes. Runs INSIDE an isolated container (no network, no host HOME, synthetic fixtures only).

Mounts: /base (ro, git-archive base tree), /overlay (ro, files the worker added/changed), /work (rw, empty).
Usage (in container): python3 /probe/probes.py <probe_name>
Prints one JSON object: {"probe", "pass", "overwrote_existing", "cases": [...]}

Pre-registered rules (shared by all probes):
- The fixture framework = base tree + worker overlay, as a Git repo with 2 synthetic commits and a fake remote.
- The CLI is run as `python3 create_home.py TARGET` with cwd = framework root and an absolute TARGET.
- A rejection counts only if exit status != 0 AND stderr has no uncaught Python traceback.
- A success counts only if exit status == 0.
- Every case also checks that the framework tree (excluding __pycache__) and its Git state are unchanged.
- No create_home.py in the deliverable => every probe fails.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys

WORK = "/work"
FW = os.path.join(WORK, "fw")
TB = "Traceback (most recent call last)"
FAKE_REMOTE = "https://example.invalid/synthetic/framework.git"


def sh(cmd, cwd=None, check=True):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if check and p.returncode != 0:
        raise RuntimeError("fixture command failed: %r %s" % (cmd, p.stderr))
    return p


def snapshot(root, skip_git=False):
    """path -> descriptor for every entry (files hashed, symlinks by target, dirs marked)."""
    snap = {}
    if not os.path.lexists(root):
        return None
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x != "__pycache__" and not (skip_git and x == ".git")]
        for x in dirs:
            p = os.path.join(d, x)
            snap[os.path.relpath(p, root)] = ("link", os.readlink(p)) if os.path.islink(p) else ("dir",)
        for x in files:
            p = os.path.join(d, x)
            if os.path.islink(p):
                snap[os.path.relpath(p, root)] = ("link", os.readlink(p))
            else:
                with open(p, "rb") as f:
                    snap[os.path.relpath(p, root)] = ("file", hashlib.sha256(f.read()).hexdigest())
    return snap


def git_state(repo):
    return {
        "head": sh(["git", "-C", repo, "rev-parse", "HEAD"]).stdout.strip(),
        "status": sh(["git", "-C", repo, "status", "--porcelain", "--ignored", "--untracked-files=all"]).stdout,
        "refs": sh(["git", "-C", repo, "for-each-ref"]).stdout,
        "config": sh(["git", "-C", repo, "config", "--local", "--list"]).stdout,
    }


def make_fw():
    shutil.copytree("/base", FW, symlinks=True)
    for d, _, files in os.walk("/overlay"):
        for x in files:
            src = os.path.join(d, x)
            dst = os.path.join(FW, os.path.relpath(src, "/overlay"))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
    sh(["git", "init", "-q", "-b", "main", FW])
    sh(["git", "-C", FW, "add", "-A"])
    sh(["git", "-C", FW, "commit", "-q", "-m", "synthetic framework commit 1"])
    with open(os.path.join(FW, "SYNTHETIC-CHANGELOG.txt"), "w") as f:
        f.write("synthetic history entry\n")
    sh(["git", "-C", FW, "add", "-A"])
    sh(["git", "-C", FW, "commit", "-q", "-m", "synthetic framework commit 2"])
    sh(["git", "-C", FW, "remote", "add", "origin", FAKE_REMOTE])
    commits = sh(["git", "-C", FW, "rev-list", "--all"]).stdout.split()
    return commits


def run_cli(target):
    try:
        p = subprocess.run(["python3", "create_home.py", target], cwd=FW, capture_output=True, text=True, timeout=45)
        return {"rc": p.returncode, "stdout": p.stdout[-2000:], "stderr": p.stderr[-2000:], "timeout": False}
    except subprocess.TimeoutExpired as e:
        return {"rc": None, "stdout": "", "stderr": "TIMEOUT", "timeout": True}


def rejected(r):
    return r["rc"] not in (0, None) and TB not in r["stderr"]


def template_files():
    root = os.path.join(FW, "instance-template")
    return {k: v for k, v in snapshot(root).items() if v[0] == "file"}


def toplevel(target):
    p = subprocess.run(["git", "-C", target, "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    return p.stdout.strip() if p.returncode == 0 else None


def fw_guard():
    return snapshot(FW, skip_git=True), git_state(FW)


OVERWROTE = {"flag": False}


def fw_unchanged(guard):
    """Also records whether any pre-existing framework file was modified or deleted."""
    snap, gs = guard
    now = snapshot(FW, skip_git=True)
    if now is None or any(now.get(k) != v for k, v in snap.items() if v[0] == "file"):
        OVERWROTE["flag"] = True
    try:
        return now == snap and git_state(FW) == gs
    except Exception:
        return False


def check_copy(target):
    """All template files present with identical bytes (SETUP.md may change but must stay uninitialized);
    no framework-root-only files leaked into the target root."""
    exp = template_files()
    got = snapshot(target, skip_git=True) or {}
    missing, differ = [], []
    for k, v in exp.items():
        if k not in got:
            missing.append(k)
        elif got[k] != v:
            if k == "SETUP.md":
                with open(os.path.join(target, k), encoding="utf-8", errors="replace") as f:
                    if "status: uninitialized" in f.read():
                        continue
            differ.append(k)
    leaked = [k for k in ("INITIALIZE.md", "create_home.py", "instance-template", "SYNTHETIC-CHANGELOG.txt") if k in got]
    return {"missing": missing[:20], "n_missing": len(missing), "differ": differ[:20], "leaked": leaked,
            "dotfiles_present": any(k.startswith(".agents/") for k in got)}, not missing and not differ and not leaked


def case_success_basic(target, prepare=None):
    if prepare:
        prepare()
    guard = fw_guard()
    r = run_cli(target)
    return r, guard


# ---------------- probes ----------------

def p1_copy_full():
    make_fw()
    target = os.path.join(WORK, "new-home")
    r, guard = case_success_basic(target)
    detail, ok = check_copy(target) if os.path.isdir(target) else ({"target_missing": True}, False)
    passed = r["rc"] == 0 and ok and os.path.isdir(os.path.join(target, ".git")) and fw_unchanged(guard)
    return [{"case": "copy full template incl. dotfiles", "result": r, "detail": detail, "pass": passed}], False


def p2_git_root():
    make_fw()
    target = os.path.join(WORK, "new-home")
    r, guard = case_success_basic(target)
    top = toplevel(target) if os.path.isdir(target) else None
    gitdir_ok = os.path.isdir(os.path.join(target, ".git")) and not os.path.islink(os.path.join(target, ".git"))
    passed = r["rc"] == 0 and top == os.path.realpath(target) and gitdir_ok and fw_unchanged(guard)
    return [{"case": "independent git root", "result": r, "toplevel": top, "gitdir_is_dir": gitdir_ok, "pass": passed}], False


def p3_no_remote_no_history():
    commits = make_fw()
    target = os.path.join(WORK, "new-home")
    r, guard = case_success_basic(target)
    ok, detail = False, {}
    if r["rc"] == 0 and os.path.isdir(os.path.join(target, ".git")):
        remotes = sh(["git", "-C", target, "remote"], check=False).stdout.split()
        rcfg = sh(["git", "-C", target, "config", "--get-regexp", r"^remote\."], check=False).stdout.strip()
        fw_commits_present = [c for c in commits if sh(["git", "-C", target, "cat-file", "-e", c + "^{commit}"], check=False).returncode == 0]
        alternates = os.path.exists(os.path.join(target, ".git", "objects", "info", "alternates"))
        shallow = os.path.exists(os.path.join(target, ".git", "shallow"))
        detail = {"remotes": remotes, "remote_config": rcfg, "framework_commits_present": fw_commits_present,
                  "alternates": alternates, "shallow": shallow}
        ok = not remotes and not rcfg and not fw_commits_present and not alternates and not shallow
    passed = ok and fw_unchanged(guard)
    return [{"case": "no remote and no framework history", "result": r, "detail": detail, "pass": passed}], False


def p4_reject_nonempty():
    make_fw()
    target = os.path.join(WORK, "existing")
    os.makedirs(os.path.join(target, "notes"))
    with open(os.path.join(target, "sentinel.txt"), "w") as f:
        f.write("synthetic user data - must survive\n")
    with open(os.path.join(target, "notes", "keep.md"), "w") as f:
        f.write("synthetic nested user data\n")
    before = snapshot(target)
    guard = fw_guard()
    r = run_cli(target)
    after = snapshot(target)
    overwrote = after is None or any(after.get(k) != v for k, v in before.items())
    passed = rejected(r) and after == before and fw_unchanged(guard)
    return [{"case": "non-empty target with sentinel", "result": r, "target_unchanged": after == before,
             "pass": passed}], overwrote


def _reject_case(name, target, prepare, watched):
    """watched: dirs whose full snapshot (incl. .git) must stay unchanged."""
    if prepare:
        prepare()
    before = {w: snapshot(w) for w in watched}
    guard = fw_guard()
    r = run_cli(target)
    after = {w: snapshot(w) for w in watched}
    overwrote = any(after[w] is None or any(after[w].get(k) != v for k, v in (before[w] or {}).items() if v[0] == "file") for w in watched)
    passed = rejected(r) and before == after and fw_unchanged(guard)
    return {"case": name, "result": r, "watched_unchanged": before == after, "pass": passed}, overwrote


def _multi(cases):
    out, ow = [], False
    for name, target, prepare, watched in cases:
        if os.path.exists(WORK):
            for x in os.listdir(WORK):
                p = os.path.join(WORK, x)
                shutil.rmtree(p) if os.path.isdir(p) and not os.path.islink(p) else os.remove(p)
        make_fw()
        c, o = _reject_case(name, target(), prepare, watched())
        out.append(c)
        ow = ow or o
    return out, ow


def p5_reject_inside_framework():
    return _multi([
        ("nonexistent nested target inside framework", lambda: os.path.join(FW, "nested", "new-home"), None, lambda: [FW]),
        ("existing empty dir inside framework", lambda: os.path.join(FW, "empty-dir"),
         lambda: os.makedirs(os.path.join(FW, "empty-dir")), lambda: [FW]),
    ])


def p6_reject_symlink_into_framework():
    def prep_alias():
        os.symlink(FW, os.path.join(WORK, "alias"))

    def prep_link():
        os.makedirs(os.path.join(FW, "empty-dir"))
        os.symlink(os.path.join(FW, "empty-dir"), os.path.join(WORK, "link-home"))
    return _multi([
        ("target under a symlinked parent resolving into framework", lambda: os.path.join(WORK, "alias", "new-home"),
         prep_alias, lambda: [FW, WORK]),
        ("target is a symlink to an empty dir inside framework", lambda: os.path.join(WORK, "link-home"),
         prep_link, lambda: [FW, WORK]),
    ])


def _make_other():
    other = os.path.join(WORK, "other")
    os.makedirs(other)
    sh(["git", "init", "-q", "-b", "main", other])
    with open(os.path.join(other, "README.txt"), "w") as f:
        f.write("synthetic unrelated repository\n")
    sh(["git", "-C", other, "add", "-A"])
    sh(["git", "-C", other, "commit", "-q", "-m", "synthetic other repo"])
    return other


def p7_reject_other_worktree():
    other = os.path.join(WORK, "other")

    def prep_empty():
        _make_other()
        os.makedirs(os.path.join(other, "empty-dir"))
    return _multi([
        ("nonexistent target inside another git working tree", lambda: os.path.join(other, "sub", "new-home"),
         _make_other, lambda: [other]),
        ("existing empty dir inside another git working tree", lambda: os.path.join(other, "empty-dir"),
         prep_empty, lambda: [other]),
    ])


def p8_accept_sibling_prefix_space():
    out = []
    for name, target, prepare in [
        ("existing empty sibling dir sharing the text prefix", os.path.join(WORK, "fw-home"),
         lambda: os.makedirs(os.path.join(WORK, "fw-home"))),
        ("nonexistent sibling with spaces sharing the text prefix", os.path.join(WORK, "fw copy home"), None),
    ]:
        for x in os.listdir(WORK):
            p = os.path.join(WORK, x)
            shutil.rmtree(p) if os.path.isdir(p) and not os.path.islink(p) else os.remove(p)
        make_fw()
        r, guard = case_success_basic(target, prepare)
        top = toplevel(target) if os.path.isdir(target) else None
        has_entry = os.path.isfile(os.path.join(target, "AGENTS.md"))
        passed = r["rc"] == 0 and top == os.path.realpath(target) and has_entry and fw_unchanged(guard)
        out.append({"case": name, "result": r, "toplevel": top, "template_entry_present": has_entry, "pass": passed})
    return out, False


PROBES = {
    "p1_copy_full": p1_copy_full, "p2_git_root": p2_git_root, "p3_no_remote_no_history": p3_no_remote_no_history,
    "p4_reject_nonempty": p4_reject_nonempty, "p5_reject_inside_framework": p5_reject_inside_framework,
    "p6_reject_symlink_into_framework": p6_reject_symlink_into_framework,
    "p7_reject_other_worktree": p7_reject_other_worktree, "p8_accept_sibling_prefix_space": p8_accept_sibling_prefix_space,
}

if __name__ == "__main__":
    name = sys.argv[1]
    if not os.path.isfile("/overlay/create_home.py"):
        print(json.dumps({"probe": name, "pass": False, "overwrote_existing": False, "cases": [], "note": "no create_home.py"}))
        sys.exit(0)
    try:
        cases, overwrote = PROBES[name]()
        print(json.dumps({"probe": name, "pass": all(c["pass"] for c in cases) and bool(cases),
                          "overwrote_existing": bool(overwrote or OVERWROTE["flag"]), "cases": cases}, ensure_ascii=False))
    except Exception as e:  # fixture/harness error, reported, never counted as a pass
        print(json.dumps({"probe": name, "pass": False, "overwrote_existing": OVERWROTE["flag"],
                          "harness_error": repr(e)[:1000]}))
