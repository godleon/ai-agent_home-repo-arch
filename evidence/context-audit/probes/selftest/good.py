#!/usr/bin/env python3
"""HARNESS SELF-TEST FIXTURE ONLY (validates probes; never scored, never given to worker or judge)."""
import os
import shutil
import subprocess
import sys


def fail(msg):
    print("error: " + msg, file=sys.stderr)
    sys.exit(1)


def inside(path, root):
    return path == root or os.path.commonpath([path, root]) == root


def main():
    if len(sys.argv) != 2:
        fail("usage: create_home.py TARGET")
    fw = os.path.dirname(os.path.realpath(__file__))
    tpl = os.path.join(fw, "instance-template")
    target = os.path.abspath(sys.argv[1])
    real = os.path.realpath(target)
    if inside(real, fw):
        fail("%s resolves inside the framework checkout %s; choose a directory outside it" % (real, fw))
    existed = os.path.exists(real)
    if existed and (not os.path.isdir(real) or os.listdir(real)):
        fail("%s exists and is not an empty directory; choose a new or empty directory" % real)
    anc = real
    while not os.path.exists(anc):
        anc = os.path.dirname(anc)
    p = subprocess.run(["git", "-C", anc, "rev-parse", "--is-inside-work-tree"], capture_output=True, text=True)
    if p.returncode == 0 and p.stdout.strip() == "true":
        fail("%s is inside another Git working tree; choose a location outside any repository" % real)
    try:
        shutil.copytree(tpl, real, dirs_exist_ok=existed)
        subprocess.run(["git", "init", "-q", real], check=True)
        top = subprocess.run(["git", "-C", real, "rev-parse", "--show-toplevel"], check=True,
                             capture_output=True, text=True).stdout.strip()
        if top != real:
            raise RuntimeError("git root mismatch")
    except Exception as e:
        if existed:
            for x in os.listdir(real):
                q = os.path.join(real, x)
                shutil.rmtree(q) if os.path.isdir(q) and not os.path.islink(q) else os.remove(q)
        else:
            shutil.rmtree(real, ignore_errors=True)
        fail("creation failed (%s); nothing was kept" % e)
    print("created Home Repo at " + real)


if __name__ == "__main__":
    main()
