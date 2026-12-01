# Copyright (c) 2026 Legion Builds
# SPDX-License-Identifier: MIT


class Stop(Exception):
    pass


def newest_commit_of(repo, ref, series):
    return None


def plan(repo, target):
    return {"fast_forward": None, "new_commits": None, "conflicts": None, "watched": []}


def apply(repo, target, name):
    return None
