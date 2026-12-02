<!-- Copyright (c) 2026 Legion Builds -->
# Fork changes

What the `paleblue-4.8` branch changes against `godot-4.8`, and why. One row per change.

| Change | Why | License |
|--------|-----|---------|
| Submodule `modules/voxel`: [Zylann/godot_voxel](https://github.com/Zylann/godot_voxel) at `4b29b07817230bfc28a542b17e7d39a7ef5fcb91` (its `master` of 2026-11-19), unmodified | Voxel Tools, built as an engine module, for editable terrain with level of detail (`VoxelLodTerrain`) | MIT, Copyright (c) 2016-2024 Marc Gilleron; notice kept in `modules/voxel/LICENSE.md` |
| `misc/paleblue/patches/voxel-main-thread-budget.patch`, applied to `modules/voxel` by `build.py` before it builds | Terrain's main-thread work stays near its time budget: (1) one budget for the whole frame, shared by the steps, instead of one budget per step; (2) the time-spread queue leaves a mesh result that is expected to end past the budget for the next frame, after it has run the first; (3) a terrain block's collision shape is built by the worker thread that meshes the block and handed to the physics server built (`shape_prepare`, below), so attaching it on the main thread is cheap (it cost 3 to 4 ms there for one block); it is the same triangle mesh as before, the same faces going to the same Jolt `MeshShape`; where the meshing task is not asked to build it (no collision viewer on the block, or a level of detail without collision) the receiver builds it as before; the stats name how many shapes arrived built and how many the main thread had to build (`collision_shapes_prepared`, `collision_shapes_unprepared`) and the longest attach (`collision_attach_longest_usec`); the deferred collision step is as upstream (an earlier version of this patch bounded it, and taking that bound out made an unexplained 39 ms frame disappear in measurements, though no cause was found), and results with a collision shape no longer have a cost average of their own; (4) per-step main-thread timings of the slowest frames, read with `VoxelEngine.get_stats()["main_thread_worst"]` and cleared with `reset_main_thread_worst()`; (5) the same stats name how long the physics thread has been busy (`physics_thread_longest_usec`, `physics_thread_total_usec`), read from the server wrapper below | MIT, as Voxel Tools; Copyright (c) 2026 Legion Builds for the changes |
| `servers/physics_3d/physics_server_3d.h`, `servers/physics_3d/physics_server_3d_wrap_mt.h`, `modules/jolt_physics/jolt_physics_server_3d.{h,cpp}`, `modules/jolt_physics/shapes/jolt_concave_polygon_shape_3d.cpp`: a call `shape_set_data_prepared(RID, data)`, which sets a shape's data and builds the server's form of it at once on the calling thread (the default just sets the data); Jolt's builds the `JPH::Shape` with `JoltShape3D::try_build()`, which already runs under the shape's own lock and keeps its result; the threaded wrapper passes it straight on, not through its command queue, like the shape creation calls beside it; and Jolt's concave shape leaves a built shape as it is when it is given the same array again | A worker thread has to do the work that Jolt otherwise does the first time a shape is added to a body. `shape_set_data` from a thread other than the main one is queued by the wrapper and runs on the main thread, which is where the build then happened (measured: the same 2 to 5 ms attach with or without the worker's part). The call is for a shape no body uses yet. Upstream's own notices in these files are untouched | as Godot (MIT) and Jolt Physics (MIT), Copyright (c) 2026 Legion Builds for the change |
| `servers/physics_3d/physics_server_3d_wrap_mt.{h,cpp}`: the physics thread times each drain of its command queue over 20 microseconds and keeps the longest and the total | With Physics > 3D > Run On Separate Thread on, the terrain's collision shapes are built on the physics thread; the main thread waits for it at `sync()` only for what it has not finished, so what the thread spends has to be read from the thread itself | as Godot (MIT), Copyright (c) 2026 Legion Builds for the change |
| `misc/paleblue/`: scripts that fetch the build packs, build the editor and export templates, and track Godot releases, with their tests | One repeatable way to build the fork and to move it to a new release | MIT, Copyright (c) 2026 Legion Builds |
| `FORK-NOTICES.md` | Source, version and license of each build pack | Copyright (c) 2026 Legion Builds |
| A section about the fork at the top of `README.md` | Points readers to the files above | as Godot |

The only changes to the Voxel Tools module are the two patches, applied to the checkout and not committed to the submodule. The engine's own source files change only where the rows above name them.

## Build flags

Windows x86_64, all targets:

| Flag | Why |
|------|-----|
| `precision=double` | World positions in 64-bit |
| `module_mono_enabled=yes` | C# |
| `d3d12=yes` with `mesa_libs`, `agility_sdk_path` | Direct3D 12 driver, when the Mesa pack is present; `d3d12=no` otherwise |
| `accesskit=yes` with `accesskit_sdk_path` | Screen reader support, when the pack is present; `accesskit=no` otherwise |
| `angle=no` | OpenGL over Direct3D 11 is not used, and its pack is not fetched |
| `use_pix=no` | The PIX profiling runtime is not linked |
| `-j12` | Default job limit; `--jobs` changes it |

## Scripts

Run them with a Python that has SCons. Paths below are relative to the repository.

1. `python misc/paleblue/fetch_deps.py` fetches the packs into `bin/deps/Godot/build_deps`
   (`--deps FOLDER` for another folder, never one on the system drive). It runs
   `misc/scripts/install_d3d12_sdk_windows.py` and `misc/scripts/install_accesskit.py` unmodified,
   with `LOCALAPPDATA` pointed at that folder. It keeps the downloaded archives as `*.kept` and
   writes their SHA-256 sums to `archives.json`. It does not replace installed packs: to fetch them
   again, or after a fetch that failed partway, first move the whole `build_deps` folder aside.
   `build.py` stops on a pack that is only partly there (files missing), and on a fetch that did not
   finish: any download still under its own name, or the `fetch-unfinished.txt` mark, which
   `fetch_deps.py` renames only after everything it was asked for has arrived.
2. `python misc/paleblue/build.py templates` builds the debug and release export templates into
   `bin/`. `editor` builds the editor, then the .NET glue, assemblies and NuGet packages
   (`bin/nupkgs`); close the editor first. `all` does both. `--dry-run` prints the commands.
   `--deps` names the folder that holds the packs (`.../Godot/build_deps`).
   Before it builds, it applies the patches in `misc/paleblue/patches` to the module each is named for
   (once; a module that has other changes is refused, so move them aside first).
   The engine build needs Python's `zstandard` module. If the Python running the script lacks it,
   SCons runs under Miniconda's Python (set `PALEBLUE_CONDA_PYTHON` if it is not found).
3. `python -m unittest discover -s misc/paleblue -p "test_*.py"` tests the scripts. It needs Python
   and git only; set `TEMP` to choose where the test repositories go.

Run one engine build at a time in a checkout: builds of different targets rewrite shared generated
source files.

To use the templates, set them as the custom debug and release templates in the project's Windows
export preset. See `FORK-NOTICES.md` before adding the Agility SDK DLLs to an exported game.

## Moving to a new Godot release

`godot-4.8` is an upstream commit, unchanged, and only moves forward. `paleblue-4.8` is that plus our
commits, and takes new releases by merge, never rebase, so no branch is ever force-pushed. The release
commit is the tag when Godot publishes one; for a pre-release it is the commit the release notes name.

1. Report only (the default; no branch moves and nothing is pushed):
   `python misc/paleblue/release.py COMMIT-OR-TAG`, or `--newest 4.8` to try upstream's newest 4.8
   commit. It fetches from `upstream`, then lists the new commits, whether `godot-4.8` can
   fast-forward, changes to files these scripts depend on, pack version changes, files changed on both
   sides, and merge conflicts.
2. Stop if it cannot fast-forward. If a watched file or a pack version changed, read the change first.
3. If a pack version changes, `--apply` merges but does not rebuild: move the `build_deps` folder
   aside, run `fetch_deps.py`, then `build.py all`.
4. With `paleblue-4.8` checked out, no uncommitted work and the editor closed:
   `python misc/paleblue/release.py COMMIT-OR-TAG --apply`. It fast-forwards `godot-4.8`, merges it
   into `paleblue-4.8`, updates the submodules and runs `build.py all` with the packs in the default
   folder (`--no-build` merges only). It refuses a commit that is not on an upstream branch or is not
   version 4.8. It never pushes. If the rebuild fails, fix it and run `build.py all`.
5. On conflicts it stops with them in the working tree. Resolve and commit, then run `build.py all`.
   `git merge --abort` undoes the merge; `godot-4.8` stays moved, and running the command again
   repeats the merge.
6. Check that Voxel Tools works with the new engine. If its pin moves, update the table above.
7. Test the game, then push both branches (a normal push; never force).

A new minor version (4.9) needs new branch names: change `BASE` and `OURS` in `release.py`.
