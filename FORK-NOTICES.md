<!-- Copyright (c) 2026 Legion Builds -->
# Fork notices: build packs

`misc/paleblue/fetch_deps.py` fetches these with Godot's own install scripts. None of them is stored
in this repository. They are linked into, or copied next to, engine binaries built here, so a game or
editor that ships those binaries must meet their terms. Versions are the ones those scripts pin.

No license below limits the territory where the software may be used or distributed. One carries
conditions on redistribution (flagged).

| Pack | Version | Source | License | Used by our builds |
|------|---------|--------|---------|--------------------|
| Mesa NIR (static libraries and headers) | 25.3.1-3 (Mesa 25.3.1) | `github.com/godotengine/godot-nir-static` releases | The source repository is MIT. The pack has no license file of its own; its source files carry their own notices (MIT, a few Apache-2.0) | Linked in when `d3d12=yes` |
| AccessKit C SDK | 0.23.1 | `github.com/godotengine/godot-accesskit-c-static` releases | MIT or Apache-2.0, at your choice; parts derived from Chromium are BSD 3-clause (`LICENSE-MIT`, `LICENSE-APACHE`, `LICENSE.chromium` in the pack) | Linked in when `accesskit=yes` |
| DirectX 12 Agility SDK | 1.618.5 | `www.nuget.org/packages/Microsoft.Direct3D.D3D12` | **FLAG: Microsoft Software License Terms (DirectX), not open source.** See below | Not linked: the build copies `D3D12Core.dll` and `d3d12SDKLayers.dll` into `bin/` |
| WinPixEventRuntime | 1.0.240308001 | `www.nuget.org/packages/WinPixEventRuntime` | MIT, Copyright (c) Microsoft Corporation (`license.txt`, `ThirdPartyNotices.txt` in the pack) | No: Godot's script always fetches it, but we build with `use_pix=no` |

## DirectX 12 Agility SDK: redistribution conditions

A summary of the pack's `LICENSE.txt`. Read the license itself before shipping either DLL.

- Use is solely on Windows.
- The pack's `distributable files.txt` lists what may be passed on: `D3D12Core.dll`,
  `d3d12SDKLayers.dll` and `d3dconfig.exe`, in object code form. An application that ships them must
  add significant primary functionality to them.
- Distributors and end users must agree to terms that protect the files and Microsoft at least as much
  as the license does, and whoever distributes them must indemnify Microsoft against claims arising
  from the application (except claims based solely on the unmodified files).
- No use of Microsoft trademarks in a way that suggests endorsement. The files may not be brought
  under a license that would require source code to be disclosed.
- An export restrictions clause requires compliance with applicable export laws, including limits on
  destinations, end users and end use. The license also says the software may collect data and check
  for updates.

A Windows export copies these DLLs into a game only if they sit beside the export template under the
names `D3D12Core.x86_64.dll` and `d3d12SDKLayers.x86_64.dll`, and the preset or project asks for
Direct3D 12. The build does not give them those names. Without them a game uses the Direct3D 12 that
comes with Windows. `d3d12SDKLayers.dll` is the debug layer; a released game has no need to ship it.
