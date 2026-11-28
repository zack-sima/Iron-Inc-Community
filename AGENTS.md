# Maintaining the community kit

This public repository mirrors art from the Iron Inc game repository (`../Iron-Inc`) for content
creators. The owner keeps it current by asking to "move necessary community files over".

## Syncing

1. Run `python3 tools/sync_from_game.py --dry-run` and read the report.
2. If nothing looks wrong, run `python3 tools/sync_from_game.py`.
3. Run `python3 tools/export_animated.py` to rebuild the animated `.glb` files in `Exports` from the
   game's render data. It rebuilds only exports whose sources changed.
4. Commit everything the sync and the export changed, `tools/synced_files.json` and
   `tools/exported_files.json` included, with a message that lists the new and changed assets. Push
   only when the owner asks.

The script copies committed files (git HEAD) only. It never touches files that aren't in
`tools/synced_files.json`, so README, LICENSE and hand-added files stay as they are.

## Rules

- **No LFS.** A file over 50 MB is skipped and reported. Don't raise the limit, add LFS, or link to
  outside hosting. If a wanted file is too big, tell the owner.
- **Our own art only.** `DENY` in the script lists bought and third-party assets: Asset Store packs
  (`Assets/Imported`, `Assets/FlatKit`, `Assets/Plugins`), the `UI_Icon_*` pack in
  `Assets/Sprites/128px`, the CC BY planet maps in `Graphics/Sprites/Tex`, fonts, and all audio
  (the owner wants music and sound effects kept out). Ask the owner before publishing anything
  from those.
- **New kinds of assets** need a `Rule` in the script and a line in the README table. A new animated
  export is an entry in `EXPORTS` in `tools/export_animated.py`.
- `Exports` is generated too: change `tools/export_animated.py`, not the `.glb` files.
- Don't hand-edit synced files here. Fix them in the game repository and sync again.
- The `.blend` files are saved by Blender 4.4. Don't open and re-save them with the 4.1 install on the
  Mac: it can drop data.
