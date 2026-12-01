# Copyright (c) 2026 Legion Builds
# SPDX-License-Identifier: MIT
"""Build the fork's Windows x86_64 editor and export templates with the fork's flags.

Usage: python misc/paleblue/build.py editor|templates|template_debug|template_release|all ...
       [--deps FOLDER] [--jobs 12] [--dry-run]

Direct3D 12 and AccessKit are turned on when fetch_deps.py has fetched their packs, off otherwise.
Run it with a Python that has SCons. The engine build also needs the `zstandard` module; if this
Python lacks it, SCons is run under Miniconda's Python instead (set PALEBLUE_CONDA_PYTHON to name
it). Nothing is installed.

The editor build also writes the .NET glue, the C# assemblies and the NuGet packages (bin/nupkgs).
It replaces the editor in bin/, so close the editor first.
"""

import argparse
import importlib.util
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import fetch_deps

REPO = Path(__file__).resolve().parents[2]
TARGETS = ("editor", "template_debug", "template_release")
GROUPS = {"templates": ["template_debug", "template_release"], "all": list(TARGETS)}

# For each pack: the folders it may be in, the files a complete one has, and the names its archive has
# while it is unfinished. Godot's install scripts remove an archive (fetch_deps.py renames it to *.kept)
# only after unpacking it, so an archive under its own name means the fetch did not finish.
PACKS = {
    "Mesa NIR": (("mesa-x86_64-msvc", "mesa"), ("bin/libNIR.windows.x86_64.lib", "godot-mesa/VERSION.info"),
                 ("godot-nir-static-x86_64-msvc-release.zip",)),
    "AccessKit": (("accesskit",), ("include", "lib/windows/x86_64/msvc/static/accesskit.lib", "version"),
                  ("accesskit.zip",)),
    "Agility SDK": (("agility_sdk",), ("build/native/bin/x64/D3D12Core.dll",), ("Agility_SDK_*.nupkg",)),
}


# What a download is called until it is unpacked: every pack's, whichever processor it is for. Godot's script
# fetches them one after another, so any of these left over means that later packs may never have been fetched.
UNFINISHED = ("*.zip", "*.nupkg")


class PackError(RuntimeError):
    """A pack that is only partly there."""


def has_pack(deps, name):
    """True if the pack is complete, False if there is no trace of it. A partial one is an error."""
    deps = Path(deps)
    folders, files, archives = PACKS[name]
    unfinished = [p.name for pattern in archives for p in deps.glob(pattern)]
    found = [deps / folder for folder in folders if (deps / folder).is_dir()]
    if not found and not unfinished:
        return False
    missing = [part for part in files if not (found and (found[0] / part).exists())]
    if unfinished or missing:
        problems = [f"unfinished download {', '.join(unfinished)}"] if unfinished else []
        problems += [f"missing {', '.join(missing)}"] if missing else []
        raise PackError(f"the {name} pack in {deps} is incomplete ({'; '.join(problems)}). "
                        "Move the whole packs folder aside and run fetch_deps.py again.")
    return True


def default_packs():
    return fetch_deps.packs_folder(fetch_deps.default_deps_root())


def check_fetch_finished(deps):
    """Refuse a packs folder that a fetch left partway, whichever download it stopped at."""
    deps = Path(deps)
    left = sorted(p.name for pattern in UNFINISHED for p in deps.glob(pattern))
    if (deps / fetch_deps.UNFINISHED_MARK).exists():
        left.append(fetch_deps.UNFINISHED_MARK)
    if left:
        raise PackError(f"a fetch into {deps} did not finish ({', '.join(left)}). "
                        "Move the whole packs folder aside and run fetch_deps.py again.")


def scons_args(target, deps, jobs):
    if target not in TARGETS:
        raise ValueError(f"unknown target: {target}")
    deps = Path(deps)
    for name in PACKS:
        has_pack(deps, name)
    check_fetch_finished(deps)
    args = [
        "platform=windows",
        f"target={target}",
        "precision=double",
        "module_mono_enabled=yes",
        "angle=no",
        "use_pix=no",
    ]
    # SCons adds "-x86_64-msvc" to mesa_libs itself.
    if has_pack(deps, "Mesa NIR"):
        agility = deps / "agility_sdk"
        has_agility = has_pack(deps, "Agility SDK")
        args += [
            "d3d12=yes",
            "mesa_libs=" + (deps / "mesa").as_posix(),
            "agility_sdk_path=" + (agility.as_posix() if has_agility else ""),
        ]
    else:
        args.append("d3d12=no")
    if has_pack(deps, "AccessKit"):
        args += ["accesskit=yes", "accesskit_sdk_path=" + (deps / "accesskit").as_posix()]
    else:
        args.append("accesskit=no")
    args.append(f"-j{jobs}")
    return args


def scons_command(python, has_zstandard, conda_python, scons_site):
    if has_zstandard:
        return [python, "-m", "SCons"]
    if conda_python:
        return [conda_python, str(Path(__file__).resolve().parent / "run_scons.py"), scons_site]
    raise RuntimeError("the engine build needs the zstandard module: this Python lacks it and no Miniconda was found")


def find_conda_python():
    candidates = [os.environ.get("PALEBLUE_CONDA_PYTHON")]
    for folder in (os.environ.get("CONDA_PREFIX"), os.environ.get("ProgramData"), os.environ.get("USERPROFILE")):
        if folder:
            candidates += [Path(folder) / "python.exe", Path(folder) / "miniconda3" / "python.exe"]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            probe = subprocess.run([str(candidate), "-B", "-c", "import zstandard"], capture_output=True)
            if probe.returncode == 0:
                return str(candidate)
    return None


def this_scons_command():
    has_zstandard = importlib.util.find_spec("zstandard") is not None
    spec = importlib.util.find_spec("SCons")
    if spec is None:
        raise RuntimeError("run this with a Python that has SCons")
    site = str(Path(spec.origin).parents[1])
    return scons_command(sys.executable, has_zstandard, None if has_zstandard else find_conda_python(), site)


def steps(targets, repo, deps, jobs, scons, python):
    """The commands to run, in order, as (name, command, time limit in seconds)."""
    repo = Path(repo)
    result = []
    for target in expand(targets):
        result.append((target, scons + ["-C", str(repo)] + scons_args(target, deps, jobs), 3600))
        if target == "editor":
            editor = repo / "bin" / "godot.windows.editor.double.x86_64.mono.console.exe"
            glue = repo / "modules" / "mono" / "glue"
            result.append(("glue", [str(editor), "--headless", "--generate-mono-glue", str(glue)], 600))
            script = repo / "modules" / "mono" / "build_scripts" / "build_assemblies.py"
            nupkgs = repo / "bin" / "nupkgs"
            assemblies = [python, str(script), f"--godot-output-dir={repo / 'bin'}", "--precision=double"]
            result.append(("assemblies", assemblies + ["--push-nupkgs-local", str(nupkgs)], 1800))
    return result


def expand(targets):
    wanted = []
    for target in targets:
        wanted += [t for t in GROUPS.get(target, [target]) if t not in wanted]
    return wanted


def needs_dotnet(targets):
    return "editor" in expand(targets)


def run_limited(command, environment, limit):
    """Run a command. Past its limit, end it with every process it started and return 124."""
    windows = os.name == "nt"
    process = subprocess.Popen(command, env=environment, start_new_session=not windows)
    try:
        return process.wait(timeout=limit)
    except BaseException as problem:
        # Ending only the direct child would leave compilers running and writing into the tree.
        if windows:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True)
        else:
            os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=60)
        if not isinstance(problem, subprocess.TimeoutExpired):
            raise
        print(f"stopped after {limit} s: {command[0]}", flush=True)
        return 124


def run(targets, deps, jobs, dry_run=False):
    """Run the build steps. Returns an exit code; a problem is printed as one line, not raised."""
    try:
        return _run(targets, deps, jobs, dry_run)
    except (RuntimeError, ValueError, OSError) as problem:
        print(f"STOPPED: {problem}", file=sys.stderr, flush=True)
        return 2
    except KeyboardInterrupt:
        print("STOPPED: interrupted", file=sys.stderr, flush=True)
        return 130


def apply_module_patches(repo, dry_run=False):
    """Apply the patches in misc/paleblue/patches to the module each names, once.

    A patch file is named <module>-<what>.patch and applies inside modules/<module>. One that is already
    applied is skipped; one that fits neither way is an error, so a build never runs on a half-patched module.
    """
    applied = []
    for patch in sorted((Path(repo) / "misc" / "paleblue" / "patches").glob("*.patch")):
        module = Path(repo) / "modules" / patch.name.split("-", 1)[0]
        if not module.is_dir():
            raise RuntimeError(f"{patch.name}: there is no module folder {module}")

        def git(*args):
            return subprocess.run(["git", "-C", str(module), "apply", *args, str(patch)],
                                  capture_output=True, text=True)

        if git("--check").returncode == 0:
            if not dry_run and git().returncode != 0:
                raise RuntimeError(f"{patch.name}: it could not be applied")
            applied.append(patch.name)
        elif git("--check", "--reverse").returncode != 0:
            raise RuntimeError(f"{patch.name}: it fits {module.name} neither applied nor not, so the module has "
                               "other changes; move them aside first")
    return applied


def _run(targets, deps, jobs, dry_run):
    environment = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", MSBUILDDISABLENODEREUSE="1", UseSharedCompilation="false")
    scons = this_scons_command()
    for name in apply_module_patches(REPO, dry_run):
        print(f"== patch {name}", flush=True)
    # All steps are worked out first, so a bad pack stops the build before anything runs.
    for name, command, limit in steps(targets, REPO, deps, jobs, scons, sys.executable):
        print(f"== {name}: {subprocess.list2cmdline(command)}", flush=True)
        if dry_run:
            continue
        if name == "assemblies":
            (REPO / "bin" / "nupkgs").mkdir(parents=True, exist_ok=True)
        start = time.monotonic()
        code = run_limited(command, environment, limit)
        print(f"== {name}: exit {code}, {time.monotonic() - start:.0f} s", flush=True)
        if code != 0:
            return code
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("targets", nargs="+", choices=list(TARGETS) + list(GROUPS))
    parser.add_argument("--deps", type=Path, default=default_packs(), help="the folder that holds the packs")
    parser.add_argument("--jobs", type=int, default=12)
    parser.add_argument("--dry-run", action="store_true", help="print the commands only")
    args = parser.parse_args()
    if needs_dotnet(args.targets) and not shutil.which("dotnet"):
        parser.error("dotnet is not on PATH")
    return run(args.targets, args.deps.resolve(), args.jobs, args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
