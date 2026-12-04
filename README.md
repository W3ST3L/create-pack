# Create server modpack (packwiz)

The [packwiz](https://packwiz.infra.link/) pack for the **Create Ultimate Selection 2** server on
Pterodactyl (server `74afe50a`). It's served from GitHub Pages:

```
https://w3st3l.github.io/create-pack/pack.toml
```

## How updates reach the server

1. **Every server start** runs `packwiz-start.sh` (startup command
   `bash packwiz-start.sh <jvm flags>`). It syncs `mods/`, `config/`, `defaultconfigs/` and
   `kubejs/` from the pack, installs a new NeoForge if `pack.toml` asks for one, then starts
   the server. If GitHub can't be reached, the server starts with what it already has.
2. A **nightly schedule** in the panel backs up, warns players, and restarts the server.
3. The **"Update from CurseForge" GitHub Action** checks CurseForge daily for a new
   Create Ultimate Selection 2 release and re-imports it. It needs the repo secret
   `CF_API_KEY`; without it, the action skips itself.

## Making changes yourself

```bash
packwiz modrinth add <slug>        # or: packwiz curseforge add <slug>
packwiz remove <name>
packwiz update --all               # update every mod, ignoring upstream CUS2
git commit -am "..." && git push   # server picks it up at its next restart
```

If you add a mod on top of the modpack, also add its `.pw.toml` path to `extra-mods.txt`,
otherwise the next CurseForge re-import will drop it.

## Mods placed by hand

Some authors block third-party downloads through the CurseForge API, and those mods aren't on
Modrinth either, so packwiz can't fetch them and they can't be published in this repo.
They're listed in `manual-mods.tsv` and live directly in the server's `mods/` folder.
packwiz never deletes files it didn't install. When an update changes this list, the action
opens an issue telling you which jars to swap.

## Notes

- `config/resourceful-config-web.json` (holds a password) and `*.bak` config backups are
  deliberately **not** in this repo.
- packwiz only overwrites a config on the server when that file changes **in the pack**.
  Local edits to other configs survive syncs.
- Players' clients must run the same version. With the CurseForge app, update the modpack
  when the server updates.
- Mods are listed as `side = "both"` because CurseForge has no side information. Client-only
  mods from the modpack's client version aren't in this (server) pack.
