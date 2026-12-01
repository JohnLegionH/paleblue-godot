# Copyright (c) 2026 Legion Builds
# SPDX-License-Identifier: MIT
"""Fetch the Direct3D 12 and AccessKit build packs with Godot's own install scripts.

Usage: python misc/paleblue/fetch_deps.py [--deps FOLDER] [--only d3d12|accesskit]

Godot's scripts install under %LOCALAPPDATA% by default. Here they get a folder of our choosing
(default: bin/deps in this repository), never one on the system drive. The scripts run unmodified,
except that nothing is deleted: a file they would remove (their downloaded archives) is renamed to
NAME.kept so it can be checked later, and they are refused if they try to remove a folder, which
only happens when a pack is already installed.

The packs end up in FOLDER/Godot/build_deps, which is where build.py looks.
"""

import argparse
import hashlib
import json
import os
import runpy
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPTS = {"d3d12": "install_d3d12_sdk_windows.py", "accesskit": "install_accesskit.py"}
# Present in the packs folder from the start of a fetch until everything asked for has been fetched.
UNFINISHED_MARK = "fetch-unfinished.txt"


def default_deps_root():
    return REPO / "bin" / "deps"


def packs_folder(deps_root):
    return Path(deps_root) / "Godot" / "build_deps"


def check_deps_root(path, system_drive=None):
    """Refuse a folder on the system drive."""
    if system_drive is None:
        system_drive = os.environ.get("SystemDrive", "")
    if system_drive and str(path).upper().startswith(system_drive.upper()):
        raise ValueError(f"the packs may not go on the system drive: {path}")


def script_environment(base, deps_root):
    env = dict(base)
    env["LOCALAPPDATA"] = str(deps_root)
    # With MSYSTEM set (Git Bash) the scripts ignore LOCALAPPDATA and install under ./bin.
    env.pop("MSYSTEM", None)
    return env


def keep_instead_of_remove(path, *args, **kwargs):
    path = Path(path)
    kept = path.with_name(path.name + ".kept")
    number = 2
    while kept.exists():
        kept = path.with_name(f"{path.name}.kept{number}")
        number += 1
    path.rename(kept)


def _refuse_tree_removal(path, *args, **kwargs):
    raise SystemExit(f"{path} exists and nothing is deleted here: move the whole packs folder aside and run again")


def _run_script(script):
    """Child process: run one of Godot's scripts with its deletions replaced."""
    os.remove = keep_instead_of_remove
    shutil.rmtree = _refuse_tree_removal
    sys.argv = [script]
    runpy.run_path(script, run_name="__main__")


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def write_manifest(folder):
    archives = {p.name: {"sha256": sha256(p), "bytes": p.stat().st_size} for p in sorted(folder.glob("*.kept*"))}
    (folder / "archives.json").write_text(json.dumps(archives, indent=2) + "\n")
    return archives


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--deps", type=Path, default=default_deps_root())
    parser.add_argument("--only", choices=sorted(SCRIPTS))
    parser.add_argument("--run-script", help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.run_script:
        _run_script(args.run_script)
        return 0

    deps = args.deps.resolve()
    try:
        check_deps_root(deps)
        deps.mkdir(parents=True, exist_ok=True)
    except (ValueError, OSError) as problem:
        print(f"STOPPED: {problem}", file=sys.stderr)
        return 2
    env = script_environment(os.environ, deps)

    folder = packs_folder(deps)
    folder.mkdir(parents=True, exist_ok=True)
    mark = folder / UNFINISHED_MARK
    # A mark left by an earlier fetch stays whatever this one does: what that one missed may still be missing.
    left_before = mark.exists()
    mark.write_text("A fetch into this folder has not finished." + chr(10))

    failed = []
    for name in [args.only] if args.only else sorted(SCRIPTS):
        script = REPO / "misc" / "scripts" / SCRIPTS[name]
        command = [sys.executable, "-B", str(Path(__file__).resolve()), "--run-script", str(script)]
        if subprocess.run(command, env=env).returncode != 0:
            failed.append(name)

    if folder.is_dir():
        for archive, facts in write_manifest(folder).items():
            print(f"{facts['sha256']}  {facts['bytes']:>11}  {archive}")
    if failed:
        print("FAILED: " + ", ".join(failed) + ". Move the packs folder aside before trying again.", file=sys.stderr)
        return 1
    if not left_before:
        keep_instead_of_remove(mark)
    print(f"Packs are in {folder}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
