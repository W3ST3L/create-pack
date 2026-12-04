#!/bin/bash
# Pterodactyl startup wrapper for the Create server.
#
#   1. Syncs mods/configs from the packwiz pack (adds, updates and removes
#      files the pack manages; never touches files it did not install).
#   2. Installs the NeoForge version the pack asks for, if it changed.
#   3. Starts the server, passing through the JVM flags given as arguments.
#
# Startup command in the panel:
#   bash packwiz-start.sh <jvm flags...>
#
# If the pack can't be reached (GitHub down, no network) the server still
# starts with whatever is already installed.

PACK_URL="${PACK_URL:-https://w3st3l.github.io/create-pack/pack.toml}"
BOOTSTRAP="packwiz-installer-bootstrap.jar"

cd /home/container || exit 1
log() { printf '\033[1m\033[36m[packwiz]\033[0m %s\n' "$*"; }

# ---- 0. one-time switch to packwiz ------------------------------------------
# Before packwiz, mods/ was hand-copied and held old duplicate jars that packwiz
# would never remove. On the first run, move it aside and keep only the
# hand-placed mods (listed one filename per line in .packwiz-manual-mods.txt).
if [ ! -f .packwiz-migrated ] && [ -d mods ]; then
  log "first run: moving old mods/ to mods.pre-packwiz/"
  mv mods mods.pre-packwiz && mkdir mods
  if [ -f .packwiz-manual-mods.txt ]; then
    while IFS= read -r f; do
      [ -n "$f" ] && [ -f "mods.pre-packwiz/$f" ] && cp -p "mods.pre-packwiz/$f" mods/ && log "kept hand-placed mod: $f"
    done < .packwiz-manual-mods.txt
  fi
  touch .packwiz-migrated
fi

# ---- 1. sync the pack -------------------------------------------------------
if [ ! -f "$BOOTSTRAP" ]; then
  log "downloading $BOOTSTRAP"
  curl -fsSL -o "$BOOTSTRAP" \
    https://github.com/packwiz/packwiz-installer-bootstrap/releases/latest/download/packwiz-installer-bootstrap.jar \
    || log "WARNING: could not download $BOOTSTRAP"
fi

if java -jar "$BOOTSTRAP" -g -s server "$PACK_URL"; then
  log "pack is up to date"
else
  log "WARNING: pack sync failed; starting with the files already installed"
fi

# ---- 2. make sure the right NeoForge is installed ---------------------------
want=$(curl -fsSL "$PACK_URL" 2>/dev/null | sed -n 's/^neoforge = "\(.*\)"/\1/p')
have=$(readlink unix_args.txt 2>/dev/null | sed -n 's#.*/neoforge/\([^/]*\)/unix_args.txt#\1#p')

if [ -n "$want" ] && [ "$want" != "$have" ]; then
  log "NeoForge ${have:-none} -> $want: installing"
  installer="neoforge-$want-installer.jar"
  if curl -fsSL -o "$installer" "https://maven.neoforged.net/releases/net/neoforged/neoforge/$want/$installer" \
     && java -jar "$installer" --install-server . >neoforge-install.log 2>&1 \
     && [ -f "libraries/net/neoforged/neoforge/$want/unix_args.txt" ]; then
    ln -sfn "libraries/net/neoforged/neoforge/$want/unix_args.txt" unix_args.txt
    log "NeoForge $want installed"
  else
    log "WARNING: NeoForge $want install failed (see neoforge-install.log); keeping ${have:-current}"
  fi
  rm -f "$installer"
fi

# ---- 3. start the server ----------------------------------------------------
exec java "$@" @unix_args.txt
