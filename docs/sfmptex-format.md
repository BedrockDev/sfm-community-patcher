# .sfmptex format and SDK for custom patches

`.sfmptex` - ZIP archive with community patch for SFM Community Patcher 4.0+.
There is no code inside: only declarative actions, so the package cannot
“execute” - it can only be validated and applied.

```
my_patch.sfmptex
├── manifest.json - manifest (required)
└── files/... - resource files for actions of the "file" type
```

## Manifesto

```json
{ 
"format": "sfmptex", 
"format_version": 1, 
"id": "com.example.shadow-lights", 
"name": "Shadowed Lights 64", 
"version": "1.0.0", 
"author": "nickname", 
"homepage": "https://github.com/...", 
"description": "Increases the shadowed lights limit to 64", 
"min_patcher_version": "4.0.0", 
"targets": [ 
{ "file": "game/tf/bin/client.dll", "sha256": "..." } 
], 
"actions": [ … ]
}
```

Required fields: `id`, `name`, `version`, `actions`.
`format` is always `sfmptex`, `format_version` is now `1` (packages newer than version
patchers are rejected). `targets[].sha256` - optional version check
target file (over the entire file, not by signature).

`source` is **author's hint**, not trust. Level Official / Verified /
Unverified calculates the community directory (see `docs/community-github.md`),
not a manifesto.

## Actions

### 1. `bytes` - byte replacement in DLL

```json
{ "type": "bytes", "file": "bin/engine.dll", "id": "hunk", 
"find": "3D 00 00 00 20", "replace": "3D 00 00 00 80", 
"max": 1, "description": "Hunk 512MB -> 2GB" }
```

* `find`/`replace` - hex strings (spaces/commas/hyphens are ignored).
* **`len(find) == len(replace)` - the size of the PE file does not change.** None 
extensions: error line, loading line, etc. must match in length. 
If a longer line is needed, this is done using the patcher’s built-in step, rather than 
community package.
* `max` — number of replacements, 1..64. Already patched occurrences (match 
with `replace`) are skipped, so the repeated apply is idempotent.
* Target only `.dll` inside `bin/`, `game/`, `tf/`, `update/`.
* The original file is backed up in `bin/backups/sfmptlib/<id>/files/…`.

### 2. `ini` - key in the text config

```json
{ "type": "ini", "file": "ReShade.ini", "section": "[PROXY]", 
"key": "ProxyLibrary", "value": "d3d9_vlk.dll" }
```

The section is created if it does not exist; the key is updated or added.
The rest of the ini contents are not affected. The file is missing - being created.
Only `.ini`, `.cfg`, `.txt` and **not** files under `bin/` are allowed
(otherwise the `ini` action could overwrite the DLL with text).

### 3. `file` - copying a file from a package

```json
{ "type": "file", "from": "files/autoexec.cfg", "to": "platform/cfg/autoexec.cfg" }
```

`from` must start with `files/`. `to` — content directories only:
`addons/`, `platform/cfg/`, `materials/`, `models/`, `sound/`, `particles/`,
`resource/`, `scripts/`. Write `.dll`, `.exe`, `.bat`, `.ps1` and others
Executable extensions are not allowed. An existing file is overwritten
(the original is backed up), when rolling back the non-existent file is deleted.

## Security rules (strict=True)

1. All paths are relative, inside the SFM directory; `..`, disks, UNC are prohibited.
2. `bytes` - only `.dll` in `bin/`, `game/`, `tf/`, `update/`.
3. `ini` - only `.ini/.cfg/.txt`, not under `bin/`.
4. `file` - only content directories, without executable extensions.
5. The size of PE files does not change.
6. Limits: ≤ 256 actions, ≤ 256 MB per file, ≤ 512 MB payload, manifest ≤ 512 KB.
7. Each change is logged in `bin/backups/sfmptlib/<id>/journal.json`; 
the log is written after each action, rollback restores the state 
**at the time of installation of the package**.

`SfmptexPackage.open(path, strict=False)` is left for trusted local
scripts and older packages, but the GUI and directory always use strict.

## SDK: PatchBuilder

```python
from sfmptlib import PatchBuilder

patch = ( 
PatchBuilder( 
"com.me.shadow-lights", "Shadowed Lights 64", "1.0.0", 
author="me", description="8 -> 64 shadowed lights", 
) 
.add_target("game/tf/bin/client.dll") 
.add_bytes( 
"game/tf/bin/client.dll", 
find="83 F8 08 7E", replace="83 F8 40 7E", 
patch_id="lights", 
) 
.add_ini("ReShade.ini", "[PROXY]", "ProxyLibrary", "d3d9_vlk.dll") 
.add_file("my_files/autoexec.cfg", "platform/cfg/autoexec.cfg")
)

patch.validate()
patch.build("shadow-lights.sfmptex")
```

`patch.manifest` - dict for saving `manifest.json`;
`patch.write_manifest(path)` - write it separately;
`patch.add_file(...)` copies a local file to the `files/` package;
`patch.add_file_bytes(...)` - the same from memory.

## Preview without recording

```python
from sfmptlib import SfmptexPackage

with SfmptexPackage.open("shadow-lights.sfmptex") as pkg: 
preview = pkg.preview(game_dir) 
for action in preview.actions: 
print(action.status, action.file, action.message, action.offsets)
```

`preview()` doesn't write anything: shows offsets for `bytes`, old/new
values for `ini`, source/destination for `file`.

##CLI

From the `sfm_patcher' directory