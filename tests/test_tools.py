"""Regression tests that call the real entry points: scripts/create-instance.sh and scripts/check.py.

Run from the framework root: python3 -m unittest discover -s tests -v
"""
import os
import re
import shutil
import subprocess
import tempfile
import unittest

FRAMEWORK = os.path.realpath(os.path.join(os.path.dirname(__file__), ".."))
TEMPLATE = os.path.join(FRAMEWORK, "instance-template")
CREATE = os.path.join(FRAMEWORK, "scripts", "create-instance.sh")


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        home = os.path.join(self.tmp, "home")
        os.mkdir(home)
        # Disposable HOME and no user/system Git config; no inherited repository selectors.
        self.env = {"HOME": home, "PATH": os.environ["PATH"], "LANG": "C.UTF-8",
                    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                    "PYTHONDONTWRITEBYTECODE": "1"}

    def run_cmd(self, *args, cwd=None, env=None):
        return subprocess.run(list(args), cwd=cwd or self.tmp, env={**self.env, **(env or {})},
                              capture_output=True, text=True)

    def create(self, target):
        return self.run_cmd(CREATE, target)

    def instance(self):
        target = os.path.join(self.tmp, "inst")
        r = self.create(target)
        self.assertEqual(r.returncode, 0, r.stderr)
        return target

    def check(self, root):
        return self.run_cmd("python3", "-B", os.path.join(root, "scripts", "check.py"), root)

    def edit(self, path, old, new):
        with open(path, encoding="utf-8") as f:
            text = f.read()
        self.assertIn(old, text)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text.replace(old, new, 1))

    def assertFails(self, root, needle):
        r = self.check(root)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn(needle, r.stdout)


class CreateInstanceTest(Base):
    def test_creates_independent_git_root_with_exact_template(self):
        target = os.path.join(self.tmp, "a", "b", "my-home")
        r = self.create(target)
        self.assertEqual(r.returncode, 0, r.stderr)
        top = self.run_cmd("git", "rev-parse", "--show-toplevel", cwd=target).stdout.strip()
        self.assertEqual(top, target)
        self.assertEqual(self.run_cmd("git", "remote", cwd=target).stdout, "")
        self.assertIn("framework commit: ", r.stdout)
        for dirpath, _, files in os.walk(TEMPLATE):
            for f in files:
                src = os.path.join(dirpath, f)
                dst = os.path.join(target, os.path.relpath(src, TEMPLATE))
                with open(src, "rb") as a, open(dst, "rb") as b:
                    self.assertEqual(a.read(), b.read(), dst)
                self.assertEqual(os.access(src, os.X_OK), os.access(dst, os.X_OK), dst)

    def test_missing_parent_does_not_hide_an_existing_nonempty_target(self):
        original = os.path.join(self.tmp, "SETUP.md")
        with open(original, "w") as f:
            f.write("owner data")
        target = os.path.join(self.tmp, "missing", "..")
        self.assertNotEqual(self.create(target).returncode, 0)
        with open(original) as f:
            self.assertEqual(f.read(), "owner data")
        self.assertFalse(os.path.lexists(os.path.join(self.tmp, "missing")))

    def test_existing_empty_directory_is_accepted(self):
        target = os.path.join(self.tmp, "empty")
        os.mkdir(target)
        self.assertEqual(self.create(target).returncode, 0)

    def test_nonempty_target_is_left_untouched(self):
        target = os.path.join(self.tmp, "used")
        os.mkdir(target)
        with open(os.path.join(target, "keep.txt"), "w") as f:
            f.write("owner data")
        r = self.create(target)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(os.listdir(target), ["keep.txt"])

    def test_target_inside_other_work_tree_is_rejected_even_with_missing_parents(self):
        outer = os.path.join(self.tmp, "outer")
        os.mkdir(outer)
        self.run_cmd("git", "init", "-q", outer)
        r = self.create(os.path.join(outer, "x", "y"))
        self.assertEqual(r.returncode, 1)
        self.assertIn("inside the Git working tree", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(outer, "x")))

    def test_target_inside_framework_via_symlink_is_rejected(self):
        link = os.path.join(self.tmp, "fw")
        os.symlink(FRAMEWORK, link)
        r = self.create(os.path.join(link, "new-instance"))
        self.assertEqual(r.returncode, 1)
        self.assertIn("inside the framework checkout", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(FRAMEWORK, "new-instance")))

    def test_caller_git_dir_does_not_redirect_init(self):
        other = os.path.join(self.tmp, "other")
        self.run_cmd("git", "init", "-q", other)
        target = os.path.join(self.tmp, "inst")
        r = self.run_cmd(CREATE, target, env={"GIT_DIR": os.path.join(other, ".git")})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.isdir(os.path.join(target, ".git")))


class CheckTest(Base):
    def test_framework_template_passes_in_template_mode(self):
        r = self.check(TEMPLATE)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("mode: template", r.stdout)

    def test_new_instance_passes_in_instance_mode(self):
        r = self.check(self.instance())
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("mode: instance", r.stdout)

    def test_template_status_must_stay_uninitialized(self):
        root = os.path.join(self.tmp, "tpl")
        shutil.copytree(TEMPLATE, root, symlinks=True)
        self.edit(os.path.join(root, "SETUP.md"), "status: uninitialized", "status: initialized")
        self.assertFails(root, "template must stay uninitialized")

    def test_broken_relative_link(self):
        root = self.instance()
        self.edit(os.path.join(root, "guides", "memory.md"), "](", "](missing.md) [x](")
        self.assertFails(root, "broken link missing.md")

    def test_skill_name_must_match_directory(self):
        root = self.instance()
        self.edit(os.path.join(root, ".agents/skills/home-wiki/SKILL.md"), "name: home-wiki", "name: wiki")
        self.assertFails(root, "frontmatter name 'wiki' != directory 'home-wiki'")

    def test_verbatim_upstream_file_must_match_pinned_blob(self):
        root = self.instance()
        with open(os.path.join(root, ".agents/skills/grilling/SKILL.md"), "a") as f:
            f.write("\nlocal edit\n")
        self.assertFails(root, "grilling/SKILL.md: content differs from upstream blob")

    def test_find_skills_upstream_body_must_match_after_local_preamble(self):
        root = self.instance()
        self.edit(os.path.join(root, ".agents/skills/find-skills/SKILL.md"), "# Find Skills", "# Find Skills!")
        self.assertFails(root, "find-skills/SKILL.md: content differs from upstream blob")

    def test_unlisted_file_in_pinned_skill(self):
        root = self.instance()
        open(os.path.join(root, ".agents/skills/skill-creator/extra.md"), "w").close()
        self.assertFails(root, "skill-creator/extra.md: not listed in ATTRIBUTION.md")

    def test_extensions_ref_must_match_attribution(self):
        root = self.instance()
        self.edit(os.path.join(root, "EXTENSIONS.md"), "`50894c1d98bc45ca1ab127213e59d6525065b5e7`", "`" + "0" * 40 + "`")
        self.assertFails(root, "find-skills: ATTRIBUTION ref")

    def initialize(self, root, remote):
        setup = os.path.join(root, "SETUP.md")
        with open(setup, encoding="utf-8") as f:
            text = f.read()
        text = text.replace("status: uninitialized", "status: initialized")
        text = text.replace("核可 remote：none", f"核可 remote：{remote}")
        text = re.sub(r"^(- [^：\n]+：)[ \t]*$", r"\1 未決定", text, flags=re.M)
        with open(setup, "w", encoding="utf-8") as f:
            f.write(text)

    def test_initialized_instance_remote_must_be_approved(self):
        root = self.instance()
        self.initialize(root, "none")
        self.assertEqual(self.check(root).returncode, 0)
        self.run_cmd("git", "remote", "add", "origin", "https://example.invalid/home.git", cwd=root)
        self.assertFails(root, "Git remote is not the SETUP.md 核可 remote")
        self.edit(os.path.join(root, "SETUP.md"), "核可 remote：none", "核可 remote：https://example.invalid/home.git (private)")
        self.assertEqual(self.check(root).returncode, 0, self.check(root).stdout)

    def test_remote_must_match_the_whole_approved_url(self):
        root = self.instance()
        url = "https://example.invalid/home"
        self.initialize(root, url + "-archive (private)")
        self.run_cmd("git", "remote", "add", "origin", url, cwd=root)
        self.assertFails(root, "is not the SETUP.md 核可 remote")

    def test_initialized_instance_needs_interview_fields(self):
        root = self.instance()
        self.initialize(root, "none")
        self.edit(os.path.join(root, "SETUP.md"), "- 主要任務： 未決定", "- 主要任務：")
        self.assertFails(root, "initialized but empty fields")

    def test_enabled_maintenance_needs_authorization_fields(self):
        root = self.instance()
        self.edit(os.path.join(root, "maintenance/state.md"), "status: not-enabled", "status: enabled")
        self.assertFails(root, "enabled but authorization fields empty")


if __name__ == "__main__":
    unittest.main()
