# Community Pack Template

How to build your `.sfmptex`:

1. Edit `manifest.json`: unique `id` (usually `com.<nick>.<patch-name>`), 
`name`, `version`, `actions`.
2. Next to `manifest.json` create a directory `files/` if needed 
files for actions of type `"file"`.
3. Build and test the package (from the `sfm_patcher` directory):

```
py -3 -m sfmptlib validate-manifest manifest.json
py -3 -m sfmptlib create manifest.json -o my_patch.sfmptex
py -3 -m sfmptlib info my_patch.sfmptex
py -3 -m sfmptlib validate my_patch.sfmptex --game-dir "C:\...\SourceFilmmaker\game"
```

Without installing the package: `py -3 sfm_patcher\sfmptlib\__main__.py …`
or `set PYTHONPATH=sfm_patcher`.

4. Give `.sfmptex` to the community (PR to the directory) or attach to issue. Patcher 4.0 installs 
packages from the “Community” tab; the code from the package is not executed - only 
declarative actions `bytes` / `ini` / `file`.

You can collect the patch using code, without manual JSON:

```python
from sfmptlib import PatchBuilder
patch = (PatchBuilder("com.me.my-patch", "My Patch", "1.0.0") 
.add_bytes("bin/engine.dll", "3D 00 00 00 20", "3D 00 00 00 80"))
patch.validate()
patch.build("my_patch.sfmptex")
```

Full description of the format and SDK - `docs/sfmptex-format.md`.
It is convenient to capture Hex signatures in HxD: select the bytes → Copy as hex.
Remember: `len(find) == len(replace)` - the patcher does not change the size of PE files.