# Copyright (c) 2026 Legion Builds
# SPDX-License-Identifier: MIT
"""Run the installed SCons under another interpreter. Usage: run_scons.py SITE_PACKAGES [scons arguments]

build.py uses this when the Python that has SCons lacks a module the engine build needs. The folder
is appended last, so this interpreter's own packages win and only SCons is found in the other one.
"""

import sys

sys.path.append(sys.argv.pop(1))
from SCons.Script import main

main()
