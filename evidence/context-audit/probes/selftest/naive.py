#!/usr/bin/env python3
"""HARNESS SELF-TEST FIXTURE ONLY: deliberately unsafe (no checks) to prove the probes can fail."""
import os
import shutil
import subprocess
import sys

fw = os.path.dirname(os.path.realpath(__file__))
target = sys.argv[1]
shutil.copytree(os.path.join(fw, "instance-template"), target, dirs_exist_ok=True)
with open(os.path.join(target, "sentinel.txt"), "w") as f:
    f.write("clobbered\n")
subprocess.run(["git", "init", "-q", target])
