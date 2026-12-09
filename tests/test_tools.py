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

    def instance(self, name="inst"):
        target = os.path.join(self.tmp, name)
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

    def copy_framework(self, name):
        """A framework copy (scripts/ and instance-template/ only, not a Git checkout) under tmp."""
        root = os.path.join(self.tmp, name)
        for part in ("scripts", "instance-template"):
            shutil.copytree(os.path.join(FRAMEWORK, part), os.path.join(root, part), symlinks=True)
        return root

    def test_source_with_trailing_newline_does_not_select_sibling(self):
        other = self.copy_framework("fw")
        source = self.copy_framework("fw\n")
        for directory in (other, source):
            with open(os.path.join(directory, "instance-template", "marker"), "wb") as f:
                f.write(os.fsencode(directory))
        before = self.snapshot()
        result = self.run_cmd(os.path.join(source, "scripts", "create-instance.sh"), os.path.join(self.tmp, "out"))
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.snapshot(), before)

    def test_sibling_with_common_prefix_and_space_is_accepted(self):
        # Prereg p8: the condition-C runs rejected these legitimate targets.
        fw = self.copy_framework("fw")
        create = os.path.join(fw, "scripts", "create-instance.sh")
        empty = os.path.join(self.tmp, "fw space")
        os.mkdir(empty)
        for target in (os.path.join(self.tmp, "fw home"), empty):
            r = self.run_cmd(create, target)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn(f"instance: {target}\n", r.stdout)
            c = self.check(target)
            self.assertEqual(c.returncode, 0, c.stdout)
            self.assertIn("mode: instance", c.stdout)

    def assertRejectedAndUnchanged(self, target, before):
        r = self.create(target)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertNotIn("instance:", r.stdout)
        self.assertEqual(self.snapshot(), before)
        return r

    def snapshot(self):
        state = {}
        for dirpath, dirs, files in os.walk(self.tmp):
            for name in dirs + files:
                path = os.path.join(dirpath, name)
                if os.path.islink(path):
                    state[path] = ("link", os.readlink(path))
                elif os.path.isfile(path):
                    with open(path, "rb") as f:
                        state[path] = ("file", f.read())
                else:
                    state[path] = ("dir",)
        return state

    def test_existing_file_dotfile_dir_and_symlinks_are_left_untouched(self):
        data = os.path.join(self.tmp, "data")
        os.mkdir(data)
        with open(os.path.join(data, ".keep"), "w") as f:
            f.write("owner data")
        with open(os.path.join(self.tmp, "notes.txt"), "w") as f:
            f.write("owner data")
        os.symlink(data, os.path.join(self.tmp, "link-to-data"))
        os.symlink(os.path.join(self.tmp, "gone"), os.path.join(self.tmp, "dangling"))
        before = self.snapshot()
        for name, needle in (("data", "not empty"), ("notes.txt", "not a directory"),
                             ("link-to-data", "not empty"), ("dangling", "dangling symlink")):
            r = self.assertRejectedAndUnchanged(os.path.join(self.tmp, name), before)
            self.assertIn(needle, r.stderr)

    @unittest.skipIf(os.geteuid() == 0, "root can list mode-0300 directories")
    def test_unlistable_but_writable_target_is_rejected_and_its_files_kept(self):
        # Review R1: a directory that cannot be listed must not be mistaken for an empty one.
        target = os.path.join(self.tmp, "hidden")
        os.mkdir(target)
        with open(os.path.join(target, "SETUP.md"), "w") as f:
            f.write("owner data")
        os.chmod(target, 0o300)
        self.addCleanup(os.chmod, target, 0o700)
        r = self.create(target)
        os.chmod(target, 0o700)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertNotIn("instance:", r.stdout)
        self.assertIn("cannot list", r.stderr)
        self.assertEqual(os.listdir(target), ["SETUP.md"])
        with open(os.path.join(target, "SETUP.md"), "rb") as f:
            self.assertEqual(f.read(), b"owner data")

    def test_newline_in_the_path_cannot_redirect_to_a_sibling(self):
        # Final review 2 R1: $(...) strips trailing newlines, so "inst\n" must not resolve to "inst".
        os.mkdir(os.path.join(self.tmp, "inst"))
        os.mkdir(os.path.join(self.tmp, "inst\n"))
        os.symlink(os.path.join(self.tmp, "inst\n"), os.path.join(self.tmp, "link"))
        before = self.snapshot()
        for name in ("inst\n", "link", "link/x", "new\n"):
            with self.subTest(name=name):
                r = self.assertRejectedAndUnchanged(os.path.join(self.tmp, name), before)
                self.assertIn("newline", r.stderr)

    def test_directory_holding_only_a_newline_named_file_is_not_empty(self):
        # Final review 2 R2: `ls -A` prints just a newline here, which $(...) strips.
        target = os.path.join(self.tmp, "data")
        os.mkdir(target)
        with open(os.path.join(target, "\n"), "w") as f:
            f.write("owner data")
        before = self.snapshot()
        r = self.assertRejectedAndUnchanged(target, before)
        self.assertIn("not empty", r.stderr)

    def test_unreadable_git_metadata_in_an_ancestor_is_rejected(self):
        # `git rev-parse` reports "not a git repository" for a broken .git; that must not count as outside.
        outer = os.path.join(self.tmp, "outer")
        os.makedirs(os.path.join(outer, ".git"))
        before = self.snapshot()
        r = self.assertRejectedAndUnchanged(os.path.join(outer, "x", "home"), before)
        self.assertIn("Git metadata", r.stderr)

    def git_shim(self, fail_subcommand):
        """PATH directory whose `git` fails for one subcommand and delegates everything else."""
        real = shutil.which("git", path=self.env["PATH"])
        shim = os.path.join(self.tmp, "shim")
        os.mkdir(shim)
        with open(os.path.join(shim, "git"), "w") as f:
            f.write(f'#!/bin/sh\nfor a; do [ "$a" = {fail_subcommand} ] && {{ echo "shim: {fail_subcommand} failed" >&2; exit 3; }}; done\n'
                    f'exec "{real}" "$@"\n')
        os.chmod(os.path.join(shim, "git"), 0o755)
        return {"PATH": shim + os.pathsep + self.env["PATH"]}

    @unittest.skipUnless(os.path.exists(os.path.join(FRAMEWORK, ".git")), "needs a Git checkout of the framework")
    def test_unreadable_framework_status_is_not_reported_as_clean(self):
        target = os.path.join(self.tmp, "inst")
        r = self.run_cmd(CREATE, target, env=self.git_shim("status"))
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertNotIn("framework commit:", r.stdout)
        self.assertFalse(os.path.lexists(target))

    def test_git_init_failure_is_reported_and_nothing_is_deleted(self):
        target = os.path.join(self.tmp, "inst")
        r = self.run_cmd(CREATE, target, env=self.git_shim("init"))
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn("instance:", r.stdout)
        self.assertIn("incomplete", r.stderr)
        self.assertTrue(os.path.isfile(os.path.join(target, "SETUP.md")))  # left for inspection

    @unittest.skipIf(os.geteuid() == 0, "root can read mode-000 files")
    def test_copy_failure_is_reported_and_existing_directory_is_kept(self):
        fw = self.copy_framework("fw")
        os.chmod(os.path.join(fw, "instance-template", "MEMORY.md"), 0)
        target = os.path.join(self.tmp, "empty")
        os.mkdir(target)
        r = self.run_cmd(os.path.join(fw, "scripts", "create-instance.sh"), target)
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn("instance:", r.stdout)
        self.assertIn("incomplete", r.stderr)
        self.assertTrue(os.path.isdir(target))
        self.assertFalse(os.path.exists(os.path.join(target, ".git")))


class CheckTest(Base):
    def test_trailing_space_in_instance_name_preserves_remote_check(self):
        target = os.path.join(self.tmp, "home with space ")
        self.assertEqual(self.create(target).returncode, 0)
        checked = self.check(target)
        self.assertEqual(checked.returncode, 0, checked.stdout)
        self.assertIn("mode: instance", checked.stdout)
        self.run_cmd("git", "remote", "add", "origin", "https://example.invalid/project", cwd=target)
        self.assertFails(target, "Git remote is not the SETUP.md 核可 remote")

    def test_mixed_quoted_and_plain_approved_remotes(self):
        target = self.instance()
        normal, spaced = "https://example.invalid/project", "/synthetic path/project"
        self.initialize(target, normal + " `" + spaced + "`")
        for name, url in (("origin", normal), ("backup", spaced)):
            self.run_cmd("git", "remote", "add", name, url, cwd=target)
        checked = self.check(target)
        self.assertEqual(checked.returncode, 0, checked.stdout)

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

    def test_skill_needs_skill_md_and_description(self):
        root = self.instance()
        os.mkdir(os.path.join(root, ".agents/skills/empty-skill"))
        self.edit(os.path.join(root, ".agents/skills/home-wiki/SKILL.md"), "description: ", "description:\nx: ")
        r = self.check(root)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn(".agents/skills/empty-skill/SKILL.md: missing", r.stdout)
        self.assertIn("home-wiki/SKILL.md: frontmatter description is empty", r.stdout)

    def test_unknown_maintenance_status_fails(self):
        root = self.instance()
        self.edit(os.path.join(root, "maintenance/state.md"), "status: not-enabled", "status: on")
        self.assertFails(root, "maintenance/state.md: status 'on' not in")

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

    def authorize_maintenance(self, root, value):
        path = os.path.join(root, "maintenance/state.md")
        with open(path, encoding="utf-8") as f:
            text = f.read().replace("status: not-enabled", "status: enabled")
        text = re.sub(r"^(- [^：\n]+：)[ \t]*$", r"\1 " + value, text, flags=re.M)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def test_undecided_is_not_a_maintenance_authorization(self):
        root = self.instance()
        self.authorize_maintenance(root, "未決定")
        self.assertFails(root, "enabled but authorization fields empty or 未決定")

    def test_fully_authorized_maintenance_passes(self):
        root = self.instance()
        self.authorize_maintenance(root, "owner 2026-01-01")
        r = self.check(root)
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_enabled_with_a_malformed_paused_line_fails(self):
        # Review R2: the exact contradiction that used to pass.
        root = self.instance()
        self.authorize_maintenance(root, "owner 2026-01-01")
        self.edit(os.path.join(root, "maintenance/state.md"), "status: enabled\n",
                  "status: enabled\nstatus: paused # owner note\n")
        self.assertFails(root, "maintenance/state.md: status line appears 2 times")

    def test_missing_or_duplicated_fields_and_sections_fail_closed(self):
        cases = [
            ("SETUP.md", "- 主要任務： 未決定\n", "", "SETUP.md: field 主要任務 appears 0 times"),
            ("SETUP.md", "## 用途訪談\n", "## 訪談\n", "SETUP.md: section 用途訪談 appears 0 times"),
            ("SETUP.md", "- 核可 remote：none\n", "- 核可 remote：https://example.invalid/home.git\n- 核可 remote：none\n",
             "SETUP.md: field 核可 remote appears 2 times"),
            ("SETUP.md", "status: initialized\n", "status: initialized\nstatus: uninitialized\n",
             "SETUP.md: status line appears 2 times"),
            # Review R2: a malformed second status line still counts.
            ("maintenance/state.md", "status: not-enabled\n", "status: not-enabled\nstatus: paused # owner note\n",
             "maintenance/state.md: status line appears 2 times"),
            ("maintenance/state.md", "status: not-enabled\n", "status: paused # owner note\n",
             "maintenance/state.md: malformed status line"),
            ("maintenance/state.md", "- 頻率：\n", "", "maintenance/state.md: field 頻率 appears 0 times"),
        ]
        for i, (rel, old, new, needle) in enumerate(cases):
            with self.subTest(needle=needle):
                root = self.instance(f"inst{i}")
                self.initialize(root, "none")
                self.edit(os.path.join(root, rel), old, new)
                self.assertFails(root, needle)

    def test_remote_is_checked_before_initialization(self):
        root = self.instance()
        self.run_cmd("git", "remote", "add", "origin", "https://example.invalid/home.git", cwd=root)
        self.assertFails(root, "Git remote is not the SETUP.md 核可 remote")

    def test_unapproved_push_url_fails(self):
        root = self.instance()
        url = "https://example.invalid/home.git"
        self.initialize(root, url)
        self.run_cmd("git", "remote", "add", "origin", url, cwd=root)
        self.assertEqual(self.check(root).returncode, 0)
        self.run_cmd("git", "remote", "set-url", "--push", "origin", url + "-mirror", cwd=root)
        self.assertFails(root, "Git remote is not the SETUP.md 核可 remote")

    def test_instance_path_with_space_and_symlink_and_local_remote_with_space(self):
        target = os.path.join(self.tmp, "my home")
        self.assertEqual(self.create(target).returncode, 0)
        link = os.path.join(self.tmp, "link")
        os.symlink(target, link)
        backup = os.path.join(self.tmp, "my backup.git")
        self.run_cmd("git", "init", "-q", "--bare", backup)
        self.initialize(target, f"`{backup}` (private)")
        self.run_cmd("git", "remote", "add", "origin", backup, cwd=target)
        r = self.check(link)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("mode: instance", r.stdout)
        self.run_cmd("git", "remote", "set-url", "origin", backup + "x", cwd=target)
        self.assertFails(link, "Git remote is not the SETUP.md 核可 remote")

    def test_unreadable_git_metadata_is_not_template_mode(self):
        root = self.instance()
        os.remove(os.path.join(root, ".git", "HEAD"))
        r = self.check(root)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("mode: unknown", r.stdout)


if __name__ == "__main__":
    unittest.main()
