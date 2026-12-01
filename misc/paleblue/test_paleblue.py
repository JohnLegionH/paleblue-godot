# Copyright (c) 2026 Legion Builds
# SPDX-License-Identifier: MIT
"""Tests for the fork's scripts. They need git and Python only: no engine, compiler or network.

The release tests make small repositories in the system temporary folder (set TEMP to choose where).
"""

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import build
import fetch_deps
import release


def make_packs(root, mesa=True, agility=True, accesskit=True):
    root = Path(root)
    files = []
    if mesa:
        files += ["mesa-x86_64-msvc/bin/libNIR.windows.x86_64.lib", "mesa-x86_64-msvc/godot-mesa/VERSION.info"]
    if agility:
        files += ["agility_sdk/build/native/bin/x64/D3D12Core.dll"]
    if accesskit:
        files += ["accesskit/include/accesskit.h", "accesskit/lib/windows/x86_64/msvc/static/accesskit.lib",
                  "accesskit/version"]
    for name in files:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")


class BuildArguments(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.deps = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_fixed_flags(self):
        args = build.scons_args("template_release", self.deps, 12)
        for flag in [
            "platform=windows",
            "target=template_release",
            "precision=double",
            "module_mono_enabled=yes",
            "angle=no",
            "use_pix=no",
            "-j12",
        ]:
            self.assertIn(flag, args)

    def test_packs_off_when_absent(self):
        args = build.scons_args("editor", self.deps, 12)
        self.assertIn("d3d12=no", args)
        self.assertIn("accesskit=no", args)

    def test_packs_on_when_present(self):
        make_packs(self.deps)
        args = build.scons_args("template_debug", self.deps, 12)
        self.assertIn("d3d12=yes", args)
        self.assertIn("accesskit=yes", args)
        self.assertIn("mesa_libs=" + (self.deps / "mesa").as_posix(), args)
        self.assertIn("agility_sdk_path=" + (self.deps / "agility_sdk").as_posix(), args)
        self.assertIn("accesskit_sdk_path=" + (self.deps / "accesskit").as_posix(), args)

    def test_d3d12_without_agility_sdk_names_no_folder(self):
        make_packs(self.deps, agility=False)
        args = build.scons_args("template_debug", self.deps, 12)
        self.assertIn("d3d12=yes", args)
        self.assertIn("agility_sdk_path=", args)

    def test_one_pack_does_not_turn_on_the_other(self):
        make_packs(self.deps, mesa=False, agility=False)
        args = build.scons_args("editor", self.deps, 12)
        self.assertIn("d3d12=no", args)
        self.assertIn("accesskit=yes", args)

    def assert_half_pack_refused(self, remove=None, leftover=None):
        make_packs(self.deps)
        if remove:
            (self.deps / remove).rename(self.deps / "moved-aside")
        if leftover:
            (self.deps / leftover).write_bytes(b"half")
        with self.assertRaises(RuntimeError):
            build.scons_args("template_debug", self.deps, 12)

    def test_a_mesa_folder_without_its_library_is_refused(self):
        self.assert_half_pack_refused(remove="mesa-x86_64-msvc/bin/libNIR.windows.x86_64.lib")

    def test_a_mesa_folder_without_its_version_is_refused(self):
        self.assert_half_pack_refused(remove="mesa-x86_64-msvc/godot-mesa/VERSION.info")

    def test_a_mesa_download_that_never_finished_is_refused(self):
        # Godot's script removes (here: renames) an archive only after it has unpacked it.
        self.assert_half_pack_refused(leftover="godot-nir-static-x86_64-msvc-release.zip")

    def test_a_mesa_download_that_never_reached_a_folder_is_refused(self):
        self.assert_half_pack_refused(remove="mesa-x86_64-msvc",
                                      leftover="godot-nir-static-x86_64-msvc-release.zip")

    def test_a_half_unpacked_accesskit_is_refused(self):
        self.assert_half_pack_refused(remove="accesskit/lib/windows/x86_64/msvc/static/accesskit.lib")

    def test_an_unfinished_accesskit_archive_is_refused(self):
        self.assert_half_pack_refused(leftover="accesskit.zip")

    def test_an_unfinished_agility_sdk_archive_is_refused(self):
        self.assert_half_pack_refused(leftover="Agility_SDK_1.618.5.nupkg")

    def test_another_processors_unfinished_mesa_download_is_refused(self):
        # Godot's script fetches these before the one the build uses: a failure there leaves nothing else.
        self.assert_half_pack_refused(remove="mesa-x86_64-msvc",
                                      leftover="godot-nir-static-arm64-llvm-release.zip")

    def test_an_unfinished_pix_download_is_refused(self):
        self.assert_half_pack_refused(leftover="WinPixEventRuntime_1.0.240308001.nupkg")

    def test_a_fetch_that_did_not_finish_is_refused(self):
        # A download that fails before its file exists leaves no other trace.
        self.assert_half_pack_refused(remove="agility_sdk", leftover="fetch-unfinished.txt")

    def test_a_kept_archive_is_not_unfinished(self):
        make_packs(self.deps)
        (self.deps / "godot-nir-static-x86_64-msvc-release.zip.kept").write_bytes(b"whole")
        (self.deps / "accesskit.zip.kept").write_bytes(b"whole")
        self.assertIn("d3d12=yes", build.scons_args("editor", self.deps, 12))

    def test_unknown_target_is_refused(self):
        with self.assertRaises(ValueError):
            build.scons_args("template", self.deps, 12)


class ModulePatches(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name)
        module = self.repo / "modules" / "voxel"
        module.mkdir(parents=True)
        (module / "a.txt").write_text("one\n")
        for command in (["init", "-q"], ["add", "a.txt"], ["-c", "user.name=t", "-c", "user.email=t@example.org",
                                                           "commit", "-q", "-m", "x"]):
            subprocess.run(["git", "-C", str(module), *command], check=True, capture_output=True)
        patches = self.repo / "misc" / "paleblue" / "patches"
        patches.mkdir(parents=True)
        (module / "a.txt").write_text("two\n")
        diff = subprocess.run(["git", "-C", str(module), "diff"], check=True, capture_output=True, text=True).stdout
        (patches / "voxel-change.patch").write_text(diff)
        subprocess.run(["git", "-C", str(module), "checkout", "--", "a.txt"], check=True, capture_output=True)
        self.file = module / "a.txt"

    def test_a_patch_is_applied_once(self):
        self.assertEqual(build.apply_module_patches(self.repo), ["voxel-change.patch"])
        self.assertEqual(self.file.read_text(), "two\n")
        self.assertEqual(build.apply_module_patches(self.repo), [])
        self.assertEqual(self.file.read_text(), "two\n")

    def test_a_dry_run_changes_nothing(self):
        self.assertEqual(build.apply_module_patches(self.repo, dry_run=True), ["voxel-change.patch"])
        self.assertEqual(self.file.read_text(), "one\n")

    def test_a_module_with_other_changes_is_refused(self):
        self.file.write_text("three\n")
        with self.assertRaises(RuntimeError):
            build.apply_module_patches(self.repo)
        self.assertEqual(self.file.read_text(), "three\n")

    def test_a_patch_for_a_missing_module_is_refused(self):
        (self.repo / "misc" / "paleblue" / "patches" / "nomodule-x.patch").write_text("")
        with self.assertRaises(RuntimeError):
            build.apply_module_patches(self.repo)


class SconsInterpreter(unittest.TestCase):
    def test_current_python_when_it_has_zstandard(self):
        command = build.scons_command("py", True, None, "sitedir")
        self.assertEqual(command, ["py", "-m", "SCons"])

    def test_conda_runs_the_installed_scons_without_zstandard(self):
        command = build.scons_command("py", False, "conda-py", "sitedir")
        self.assertEqual(command[0], "conda-py")
        self.assertEqual(Path(command[1]).name, "run_scons.py")
        self.assertEqual(command[2], "sitedir")

    def test_refuses_when_neither_has_zstandard(self):
        with self.assertRaises(RuntimeError):
            build.scons_command("py", False, None, "sitedir")


class EditorSteps(unittest.TestCase):
    def test_editor_gets_glue_and_assemblies_and_templates_do_not(self):
        repo = Path("repo")
        names = [step[0] for step in build.steps(["editor"], repo, Path("deps"), 12, ["scons"], "py")]
        self.assertEqual(names, ["editor", "glue", "assemblies"])
        names = [step[0] for step in build.steps(["templates"], repo, Path("deps"), 12, ["scons"], "py")]
        self.assertEqual(names, ["template_debug", "template_release"])


class Steps(unittest.TestCase):
    def test_all_needs_dotnet_like_editor_does(self):
        self.assertTrue(build.needs_dotnet(["all"]))
        self.assertTrue(build.needs_dotnet(["editor"]))
        self.assertFalse(build.needs_dotnet(["templates"]))

    def test_a_step_past_its_limit_takes_its_children_with_it(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            beat = Path(folder) / "beat"
            # The grandchild stands in for a compiler: it adds to a file until it is stopped (20 s at most).
            grandchild = """
import sys, time
for _ in range(200):
    open(sys.argv[1], 'a').write('.'); time.sleep(0.1)
"""
            child = "import subprocess, sys; subprocess.run([sys.executable, '-c', sys.argv[1], sys.argv[2]])"
            code = build.run_limited([sys.executable, "-c", child, grandchild, str(beat)], dict(os.environ), 3)
            self.assertNotEqual(code, 0)
            size = beat.stat().st_size
            time.sleep(1.5)  # a real wait: it shows that nothing is still writing
            self.assertEqual(beat.stat().st_size, size)


class PlainErrors(unittest.TestCase):
    """A problem is one line saying what to do, with an exit code: never a traceback."""

    def quiet(self, function, *args):
        errors = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(errors):
            try:
                code = function(*args)
            except Exception as problem:
                self.fail(f"raised {type(problem).__name__}: {problem}")
        return code, errors.getvalue()

    def test_no_scons_is_reported(self):
        with mock.patch.object(build, "this_scons_command", side_effect=RuntimeError("no SCons here")):
            code, errors = self.quiet(build.run, ["editor"], Path("deps"), 12)
        self.assertEqual(code, 2)
        self.assertIn("STOPPED: no SCons here", errors)

    def test_a_command_that_cannot_start_is_reported(self):
        with mock.patch.object(build, "this_scons_command", return_value=["scons"]):
            with mock.patch.object(build, "run_limited", side_effect=FileNotFoundError("not found: scons")):
                code, errors = self.quiet(build.run, ["editor"], Path("deps"), 12)
        self.assertEqual(code, 2)
        self.assertIn("STOPPED:", errors)

    def test_a_half_pack_is_reported_before_anything_runs(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "accesskit.zip").write_bytes(b"half")
            ran = mock.patch.object(build, "run_limited", side_effect=AssertionError("started a build"))
            with ran, mock.patch.object(build, "this_scons_command", return_value=["scons"]):
                code, errors = self.quiet(build.run, ["templates"], Path(folder), 12)
        self.assertEqual(code, 2)
        self.assertIn("accesskit", errors)

    def test_a_packs_folder_on_the_system_drive_is_reported(self):
        drive = mock.patch.dict(os.environ, {"SystemDrive": "C:"})
        with drive, mock.patch("sys.argv", ["fetch_deps.py", "--deps", "C:\deps"]):
            with mock.patch.object(Path, "resolve", lambda self: self):
                code, errors = self.quiet(fetch_deps.main)
        self.assertEqual(code, 2)
        self.assertIn("STOPPED:", errors)


class FetchMarker(unittest.TestCase):
    def fetch(self, folder, results):
        codes = iter(results)

        def fake(command, env):
            (fetch_deps.packs_folder(folder)).mkdir(parents=True, exist_ok=True)
            return subprocess.CompletedProcess(command, next(codes))

        with mock.patch.object(fetch_deps.subprocess, "run", fake), mock.patch.dict(os.environ, {"SystemDrive": "Q:"}):
            with mock.patch("sys.argv", ["fetch_deps.py", "--deps", str(folder)]):
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    return fetch_deps.main()

    def test_a_failed_fetch_leaves_the_mark_that_stops_a_build(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(self.fetch(Path(folder), [0, 1]), 1)
            self.assertTrue((fetch_deps.packs_folder(folder) / "fetch-unfinished.txt").is_file())

    def test_a_whole_fetch_leaves_no_mark(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(self.fetch(Path(folder), [0, 0]), 0)
            self.assertFalse((fetch_deps.packs_folder(folder) / "fetch-unfinished.txt").exists())


class DepsFolder(unittest.TestCase):
    def test_refuses_the_system_drive(self):
        with self.assertRaises(ValueError):
            fetch_deps.check_deps_root("C:\\Users\\example\\deps", system_drive="C:")

    def test_accepts_another_drive(self):
        fetch_deps.check_deps_root("E:\\deps", system_drive="C:")

    def test_environment_keeps_the_packs_out_of_the_profile(self):
        env = fetch_deps.script_environment({"LOCALAPPDATA": "C:\\x", "MSYSTEM": "MINGW64"}, Path("E:/deps"))
        self.assertEqual(Path(env["LOCALAPPDATA"]), Path("E:/deps"))
        self.assertNotIn("MSYSTEM", env)

    def test_remove_keeps_the_file_aside(self):
        with tempfile.TemporaryDirectory() as folder:
            archive = Path(folder) / "pack.zip"
            archive.write_bytes(b"one")
            fetch_deps.keep_instead_of_remove(archive)
            archive.write_bytes(b"two")
            fetch_deps.keep_instead_of_remove(archive)
            kept = sorted(p.read_bytes() for p in Path(folder).iterdir())
            self.assertFalse(archive.exists())
            self.assertEqual(kept, [b"one", b"two"])


class Release(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.repo = Path(self.tmp.name)
        self.git("init", "-q", "-b", "upstream-line")
        self.git("config", "user.name", "Test User")
        self.git("config", "user.email", "test@example.org")
        self.git("config", "core.autocrlf", "false")
        self.base = self.commit({"version.py": version(8, "rc"), "engine.txt": "one\n"}, "base")
        self.git("branch", "godot-4.8")
        self.git("switch", "-q", "-c", "paleblue-4.8")
        self.ours = self.commit({"ours.txt": "fork\n"}, "fork change")
        self.git("switch", "-q", "upstream-line")

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        return subprocess.run(
            ["git", "-C", str(self.repo), *args], check=True, capture_output=True, text=True
        ).stdout.strip()

    def commit(self, files, message):
        for name, text in files.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, newline="\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        if self.git("rev-parse", "--abbrev-ref", "HEAD") == "upstream-line":
            self.git("update-ref", "refs/remotes/upstream/master", "HEAD")
        return self.git("rev-parse", "HEAD")

    def refs(self):
        return self.git("for-each-ref", "--format=%(refname) %(objectname)")

    def test_newest_commit_of_a_version_stops_before_the_next(self):
        last = self.commit({"engine.txt": "two\n"}, "more 4.8")
        self.commit({"version.py": version(9, "dev")}, "start 4.9")
        self.commit({"engine.txt": "three\n"}, "4.9 work")
        self.assertEqual(release.newest_commit_of(self.repo, "upstream-line", "4.8"), last)

    def test_plan_reports_a_clean_update_and_moves_nothing(self):
        target = self.commit({"engine.txt": "two\n", "misc/scripts/install_accesskit.py": 'ac_version = "9"\n'}, "up")
        self.git("switch", "-q", "paleblue-4.8")
        before = self.refs()
        plan = release.plan(self.repo, target)
        self.assertTrue(plan["fast_forward"])
        self.assertEqual(plan["new_commits"], 1)
        self.assertEqual(plan["conflicts"], [])
        self.assertIn("misc/scripts/install_accesskit.py", plan["watched"])
        self.assertEqual(self.refs(), before)
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_plan_names_the_conflicting_file(self):
        target = self.commit({"ours.txt": "upstream\n"}, "same file")
        self.assertEqual(release.plan(self.repo, target)["conflicts"], ["ours.txt"])

    def test_apply_moves_forward_and_merges(self):
        target = self.commit({"engine.txt": "two\n"}, "up")
        self.git("switch", "-q", "paleblue-4.8")
        self.assertEqual(release.apply(self.repo, target, "4.8-test"), [])
        self.assertEqual(self.git("rev-parse", "godot-4.8"), target)
        parents = self.git("log", "-1", "--format=%P", "paleblue-4.8").split()
        self.assertEqual(parents, [self.ours, target])

    def test_apply_stops_when_not_a_fast_forward(self):
        self.git("switch", "-q", "godot-4.8")
        self.commit({"side.txt": "side\n"}, "not upstream")
        self.git("switch", "-q", "upstream-line")
        target = self.commit({"engine.txt": "two\n"}, "up")
        self.git("switch", "-q", "paleblue-4.8")
        before = self.refs()
        with self.assertRaises(release.Stop):
            release.apply(self.repo, target, "4.8-test")
        self.assertEqual(self.refs(), before)

    def test_apply_stops_on_uncommitted_work(self):
        target = self.commit({"engine.txt": "two\n"}, "up")
        self.git("switch", "-q", "paleblue-4.8")
        (self.repo / "ours.txt").write_text("edited\n")
        before = self.refs()
        with self.assertRaises(release.Stop):
            release.apply(self.repo, target, "4.8-test")
        self.assertEqual(self.refs(), before)

    def run_main(self, *arguments):
        # main() rebuilds the engine after a merge. A test must never reach the real build, whatever it passes.
        no_build = mock.patch.object(release.build, "run", side_effect=AssertionError("reached the real build"))
        with no_build, mock.patch.object(release, "REPO", self.repo):
            with mock.patch("sys.argv", ["release.py", *arguments]):
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    return release.main()

    def test_apply_again_after_an_aborted_merge_still_merges(self):
        target = self.commit({"ours.txt": "upstream\n"}, "same file")
        self.git("switch", "-q", "paleblue-4.8")
        options = [target, "--apply", "--no-fetch", "--no-build"]
        self.assertEqual(self.run_main(*options), 3)
        self.git("merge", "--abort")
        self.assertEqual(self.run_main(*options), 3)

    def test_default_run_moves_nothing(self):
        target = self.commit({"engine.txt": "two\n"}, "up")
        self.git("switch", "-q", "paleblue-4.8")
        before = self.refs()
        self.assertEqual(self.run_main(target, "--no-fetch"), 0)
        self.assertEqual(self.refs(), before)

    def assert_apply_refused(self, target):
        self.git("switch", "-q", "paleblue-4.8")
        before = self.refs()
        with self.assertRaises(release.Stop):
            release.apply(self.repo, target, "4.8-test")
        self.assertEqual(self.refs(), before)

    def test_apply_stops_on_a_commit_that_is_not_upstreams(self):
        self.git("switch", "-q", "-c", "side", "paleblue-4.8")
        self.assert_apply_refused(self.commit({"side.txt": "side\n"}, "our own work"))

    def test_apply_stops_on_another_version(self):
        self.assert_apply_refused(self.commit({"version.py": version(9, "dev")}, "start 4.9"))

    def test_plan_still_warns_after_the_base_has_moved(self):
        target = self.commit({"misc/scripts/install_accesskit.py": 'ac_version = "9"\n'}, "new pack")
        self.git("branch", "-f", "godot-4.8", target)
        facts = release.plan(self.repo, target)
        self.assertEqual(facts["new_commits"], 1)
        self.assertIn("misc/scripts/install_accesskit.py", facts["watched"])
        self.assertEqual(facts["pins_changed"], ["ac_version"])

    def test_apply_does_not_rebuild_on_old_packs(self):
        target = self.commit({"misc/scripts/install_accesskit.py": 'ac_version = "9"\n'}, "new pack")
        self.git("switch", "-q", "paleblue-4.8")
        # run_main fails the test if the build is reached.
        self.assertEqual(self.run_main(target, "--apply", "--no-fetch"), 4)
        self.assertEqual(self.git("log", "-1", "--format=%P", "paleblue-4.8").split(), [self.ours, target])

    def test_apply_reports_conflicts_and_leaves_them_to_resolve(self):
        target = self.commit({"ours.txt": "upstream\n"}, "same file")
        self.git("switch", "-q", "paleblue-4.8")
        self.assertEqual(release.apply(self.repo, target, "4.8-test"), ["ours.txt"])
        self.assertEqual(self.git("rev-parse", "paleblue-4.8"), self.ours)
        self.assertIn("ours.txt", self.git("diff", "--name-only", "--diff-filter=U"))


def version(minor, status):
    return f'major = 4\nminor = {minor}\npatch = 0\nstatus = "{status}"\n'


if __name__ == "__main__":
    unittest.main()
