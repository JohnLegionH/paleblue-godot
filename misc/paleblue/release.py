# Copyright (c) 2026 Legion Builds
# SPDX-License-Identifier: MIT
"""Bring the fork to a new Godot release.

    python misc/paleblue/release.py --newest 4.8             report only (the default)
    python misc/paleblue/release.py COMMIT-OR-TAG            report only
    python misc/paleblue/release.py COMMIT-OR-TAG --apply    move, merge and rebuild

godot-4.8 holds upstream's release commit exactly and only ever moves forward. paleblue-4.8 is ours
and takes upstream's work by merge, never by rebase, so neither branch ever needs a forced push.
Without --apply nothing is moved: the report comes from `git merge-tree`, which merges in memory.
This script never pushes.

COMMIT-OR-TAG is the release commit: the tag once Godot publishes one, and for a pre-release the
commit its release notes name. --newest picks upstream's newest commit that version.py still calls
that version, which suits a trial run only.
"""

import argparse
import re
import subprocess
import sys
from pathlib import Path

import build

REPO = Path(__file__).resolve().parents[2]
BASE = "godot-4.8"
OURS = "paleblue-4.8"
# Upstream files that this fork's scripts depend on. A change here needs a person to look.
WATCHED = (
    "version.py",
    "SConstruct",
    "platform_methods.py",
    "platform/windows/detect.py",
    "platform/windows/SCsub",
    "drivers/d3d12/SCsub",
    "misc/scripts/install_accesskit.py",
    "misc/scripts/install_d3d12_sdk_windows.py",
    "modules/mono/build_scripts/build_assemblies.py",
)
PINS = {
    "misc/scripts/install_accesskit.py": ("ac_version",),
    "misc/scripts/install_d3d12_sdk_windows.py": ("mesa_version", "pix_version", "agility_sdk_version"),
}


class Stop(Exception):
    """A state this script will not change."""


def git(repo, *args, allowed=(0,)):
    done = subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8", timeout=1800
    )
    if done.returncode not in allowed:
        raise Stop(f"git {' '.join(args)} failed ({done.returncode}): {done.stderr.strip()}")
    return done.stdout.strip(), done.returncode


def resolve(repo, ref):
    return git(repo, "rev-parse", "--verify", f"{ref}^{{commit}}")[0]


def show(repo, commit, path):
    text, code = git(repo, "show", f"{commit}:{path}", allowed=(0, 128))
    return text if code == 0 else ""


def version_of(repo, commit):
    values = dict(re.findall(r'^(\w+)\s*=\s*"?([^"\n]*)"?\s*$', show(repo, commit, "version.py"), re.M))
    number = f"{values.get('major')}.{values.get('minor')}"
    if values.get("patch", "0") != "0":
        number += f".{values['patch']}"
    return f"{number}-{values.get('status')}"


def series_of(repo, commit):
    return ".".join(version_of(repo, commit).split("-")[0].split(".")[:2])


def newest_commit_of(repo, ref, series):
    """The newest commit on ref's first-parent line whose version.py is still this major.minor."""
    tip = resolve(repo, ref)
    if series_of(repo, tip) == series:
        return tip
    changes = git(repo, "log", "--first-parent", "--format=%H", tip, "--", "version.py")[0].split()
    for change in changes:
        parent, code = git(repo, "rev-parse", "--verify", "--quiet", f"{change}^1", allowed=(0, 1))
        if code == 0 and series_of(repo, parent) == series:
            return parent
    raise Stop(f"no commit of version {series} on {ref}")


def is_ancestor(repo, older, newer):
    return git(repo, "merge-base", "--is-ancestor", older, newer, allowed=(0, 1))[1] == 0


def merge_conflicts(repo, ours, theirs):
    """Files that would conflict. Merges in memory: no branch, index or working file changes."""
    output, code = git(repo, "merge-tree", "--write-tree", "--name-only", "--no-messages", ours, theirs, allowed=(0, 1))
    return sorted(set(output.splitlines()[1:])) if code == 1 else []


def pins(repo, commit):
    found = {}
    for path, names in PINS.items():
        text = show(repo, commit, path)
        for name in names:
            match = re.search(rf'^{name}\s*=\s*"([^"]*)"', text, re.M)
            found[name] = match.group(1) if match else None
    return found


def changed_files(repo, older, newer):
    return git(repo, "diff", "--name-only", "--no-renames", older, newer)[0].splitlines()


def plan(repo, target):
    base, ours, target = resolve(repo, BASE), resolve(repo, OURS), resolve(repo, target)
    # What is new to our branch. godot-4.8 may already have moved, if a merge was aborted.
    merged = git(repo, "merge-base", ours, target)[0]
    changed = changed_files(repo, merged, target)
    before, after = pins(repo, merged), pins(repo, target)
    return {
        "base": base,
        "merged": merged,
        "ours": ours,
        "target": target,
        "fast_forward": is_ancestor(repo, base, target),
        "new_commits": int(git(repo, "rev-list", "--count", f"{merged}..{target}")[0]),
        "changed": changed,
        "watched": [path for path in WATCHED if path in changed],
        "conflicts": merge_conflicts(repo, ours, target),
        "version_before": version_of(repo, merged),
        "version_after": version_of(repo, target),
        "pins_before": before,
        "pins_after": after,
        "pins_changed": [name for name in after if after[name] != before[name]],
    }


def apply(repo, target, name):
    """Move godot-4.8 forward and merge it into paleblue-4.8. Returns the conflicting files."""
    target = resolve(repo, target)
    if git(repo, "status", "--porcelain", "--untracked-files=no")[0]:
        raise Stop("there is uncommitted work: commit it first")
    if git(repo, "rev-parse", "--abbrev-ref", "HEAD")[0] != OURS:
        raise Stop(f"check out {OURS} first")
    if not git(repo, "for-each-ref", "--count=1", "--contains", target, "refs/remotes/upstream")[0]:
        raise Stop(f"{target} is not on any upstream branch: {BASE} only ever holds upstream's own commits")
    series = BASE.split("-", 1)[1]
    if series_of(repo, target) != series:
        raise Stop(f"{target} is version {version_of(repo, target)}, not {series}")
    if not is_ancestor(repo, BASE, target):
        raise Stop(f"{BASE} cannot fast-forward to {target}: it holds commits the release does not")
    # A fetch from this repository into a branch is refused by git unless it is a fast-forward.
    git(repo, "fetch", "--quiet", ".", f"{target}:refs/heads/{BASE}")
    _, code = git(repo, "merge", "--no-ff", "-m", f"Merge Godot {name} into {OURS}", BASE, allowed=(0, 1))
    if code == 0:
        return []
    conflicts = git(repo, "diff", "--name-only", "--diff-filter=U")[0].splitlines()
    if not conflicts:
        raise Stop("the merge failed without a file conflict; see `git status`")
    return conflicts


def report(repo, facts):
    print(f"{BASE}: {facts['base']}")
    print(f"last upstream commit in {OURS}: {facts['merged']} ({facts['version_before']})")
    print(f"target:    {facts['target']} ({facts['version_after']})")
    print(f"{OURS}: {facts['ours']}")
    print(f"fast-forward of {BASE}: {'yes' if facts['fast_forward'] else 'NO - stop here'}")
    print(f"new upstream commits: {facts['new_commits']}, files changed: {len(facts['changed'])}")
    for line in git(repo, "log", "--first-parent", "--format=  %h %s", f"{facts['merged']}..{facts['target']}")[0].splitlines():
        print(line)
    print("watched files changed: " + (", ".join(facts["watched"]) or "none"))
    for name, after in facts["pins_after"].items():
        before = facts["pins_before"][name]
        print(f"pack pin {name}: {before}" + ("" if before == after else f" -> {after}  (fetch the packs again)"))
    ours = set(changed_files(repo, facts["merged"], facts["ours"]))
    print("files changed both here and upstream: " + (", ".join(sorted(ours & set(facts["changed"]))) or "none"))
    print("merge conflicts: " + (", ".join(facts["conflicts"]) or "none"))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("target", nargs="?", help="the release tag or commit")
    parser.add_argument("--newest", metavar="X.Y", help="use upstream's newest commit of this version (report only)")
    parser.add_argument("--apply", action="store_true", help="move the branches, merge and rebuild")
    parser.add_argument("--no-fetch", action="store_true", help="do not fetch from upstream first")
    parser.add_argument("--no-build", action="store_true", help="with --apply: merge only")
    args = parser.parse_args()
    if bool(args.target) == bool(args.newest):
        parser.error("give a tag or commit, or --newest X.Y")
    if args.apply and args.newest:
        parser.error("--apply needs the release's tag or commit, not --newest")

    try:
        if not args.no_fetch:
            git(REPO, "fetch", "--quiet", "--tags", "upstream")
        target = args.target
        if args.newest:
            branch = f"upstream/{args.newest}"
            exists = git(REPO, "rev-parse", "--verify", "--quiet", branch, allowed=(0, 1))[1] == 0
            target = newest_commit_of(REPO, branch if exists else "upstream/master", args.newest)
        facts = plan(REPO, target)
        report(REPO, facts)
        if not facts["fast_forward"]:
            return 2
        if not args.apply:
            print("Dry run: no branch was moved, merged or pushed.")
            return 0
        # Asked of our branch, not godot-4.8: that one has already moved if a merge was aborted.
        if is_ancestor(REPO, facts["target"], facts["ours"]):
            print("Nothing new to merge. If the last rebuild failed, run build.py all.")
            return 0
        conflicts = apply(REPO, target, facts["version_after"] if args.target == facts["target"] else args.target)
        if not conflicts and (REPO / ".gitmodules").is_file():
            git(REPO, "submodule", "update", "--init")
    except Stop as stop:
        print(f"STOPPED: {stop}", file=sys.stderr)
        return 2
    if conflicts:
        print("MERGE CONFLICTS, left in the working tree: " + ", ".join(conflicts), file=sys.stderr)
        print("Resolve and commit them, then run build.py all. `git merge --abort` undoes the merge.", file=sys.stderr)
        return 3
    print(f"Merged. {BASE} and {OURS} are not pushed.")
    if args.no_build:
        return 0
    if facts["pins_changed"]:
        print("NOT rebuilt: these pack versions changed: " + ", ".join(facts["pins_changed"]), file=sys.stderr)
        print("Move the packs folder aside, run fetch_deps.py, then build.py all.", file=sys.stderr)
        return 4
    code = build.run(["all"], build.default_packs(), 12)
    if code != 0:
        print("The rebuild FAILED: do not push until it builds.", file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
