#!/usr/bin/env python3
"""Re-import the latest Create Ultimate Selection 2 server pack from CurseForge.

Run from the pack root (where pack.toml is). Needs:
  - env CF_API_KEY: a CurseForge Core API key (https://console.curseforge.com)
  - packwiz on PATH (or env PACKWIZ)

What it does:
  1. Finds the newest release of the modpack that has a server pack.
     If it matches upstream.json, it stops (nothing to do).
  2. Downloads that server pack, replaces mods/ with its enabled jars (keeping the
     mods listed in extra-mods.txt) and copies its config/, defaultconfigs/ and kubejs/
     over the pack's.
  3. Runs `packwiz curseforge detect` to turn jars into metadata.
  4. Mods that CurseForge won't let third-party tools download are switched to the
     identical file on Modrinth when there is one; the rest are removed from the pack
     and listed in manual-mods.tsv for placing on the server by hand.
     Jars that no site recognises are treated the same way, so no jar is ever
     committed to the (public) repo.
  5. Updates the pack/NeoForge version in pack.toml, refreshes the index and
     writes upstream.json.

Exit code 0 = updated or already current. It prints `changed=true|false` and
`manual_changed=true|false` to $GITHUB_OUTPUT when that is set.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

SLUG = "create-ultimate-selection-2"
GAME_MINECRAFT = 432
CLASS_MODPACKS = 4471
CF = "https://api.curseforge.com"
MODRINTH = "https://api.modrinth.com/v2"
UA = "create-pack-updater/1.0 (github.com/W3ST3L/create-pack)"
OVERRIDE_DIRS = ("config", "defaultconfigs", "kubejs")

ROOT = Path.cwd()
PACKWIZ = os.environ.get("PACKWIZ", "packwiz")


def http_json(url: str, *, data: dict | None = None, cf: bool = False):
    headers = {"User-Agent": UA, "Accept": "application/json"}
    body = None
    if cf:
        headers["x-api-key"] = os.environ["CF_API_KEY"]
    if data is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(data).encode()
    req = urllib.request.Request(url, data=body, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        detail = e.read(500).decode("utf-8", "replace")
        hint = ""
        if cf and e.code == 403:
            hint = (" -- CurseForge rejected the API key. Check the CF_API_KEY secret is the"
                    " key from https://console.curseforge.com (API keys), with no extra spaces.")
        sys.exit(f"HTTP {e.code} from {url}: {detail.strip()[:300]}{hint}")


def download(url: str, dest: Path) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=600) as r, open(dest, "wb") as f:
        shutil.copyfileobj(r, f)


def sha1(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def packwiz(*args: str) -> None:
    subprocess.run([PACKWIZ, *args], check=True, stdin=subprocess.DEVNULL)


def set_output(**kv: str) -> None:
    out = os.environ.get("GITHUB_OUTPUT")
    for k, v in kv.items():
        print(f"{k}={v}")
        if out:
            with open(out, "a") as f:
                f.write(f"{k}={v}\n")


def toml_field(text: str, key: str) -> str | None:
    m = re.search(rf'^{re.escape(key)} = "?([^"\n]*)"?$', text, re.M)
    return m.group(1) if m else None


def latest_release() -> tuple[int, dict]:
    res = http_json(
        f"{CF}/v1/mods/search?gameId={GAME_MINECRAFT}&classId={CLASS_MODPACKS}&slug={SLUG}", cf=True
    )["data"]
    if not res:
        sys.exit(f"modpack {SLUG!r} not found on CurseForge")
    project_id = res[0]["id"]
    files = http_json(f"{CF}/v1/mods/{project_id}/files?pageSize=50", cf=True)["data"]
    candidates = [
        f for f in files
        if f.get("releaseType") == 1 and not f.get("isServerPack") and f.get("serverPackFileId")
    ]
    if not candidates:
        sys.exit("no release with a server pack found")
    candidates.sort(key=lambda f: f["fileDate"], reverse=True)
    return project_id, candidates[0]


def main() -> None:
    upstream_path = ROOT / "upstream.json"
    current = json.loads(upstream_path.read_text()) if upstream_path.exists() else {}

    project_id, release = latest_release()
    if current.get("file_id") == release["id"] and not os.environ.get("FORCE"):
        print(f"already on {release['displayName']} ({release['id']})")
        set_output(changed="false", manual_changed="false")
        return
    print(f"importing {release['displayName']} (file {release['id']}, server pack {release['serverPackFileId']})")

    work = Path(tempfile.mkdtemp(prefix="cus2-"))
    zip_path = work / "server.zip"
    url = http_json(
        f"{CF}/v1/mods/{project_id}/files/{release['serverPackFileId']}/download-url", cf=True
    )["data"]
    download(url, zip_path)
    extract = work / "x"
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(extract)
    # The server pack may be wrapped in a single top-level folder.
    src = extract
    if not (src / "mods").is_dir():
        subdirs = [p for p in extract.iterdir() if p.is_dir() and (p / "mods").is_dir()]
        if not subdirs:
            sys.exit("server pack has no mods/ folder")
        src = subdirs[0]

    # ---- mods: keep extras, replace everything else with upstream jars ----
    extras = [
        l.strip() for l in (ROOT / "extra-mods.txt").read_text().splitlines()
        if l.strip() and not l.startswith("#")
    ]
    keep = work / "keep"
    keep.mkdir()
    for rel in extras:
        if (ROOT / rel).exists():
            shutil.copy2(ROOT / rel, keep / Path(rel).name)
    mods = ROOT / "mods"
    shutil.rmtree(mods)
    mods.mkdir()
    for f in keep.iterdir():
        shutil.copy2(f, mods / f.name)

    jar_sha1: dict[str, str] = {}
    for jar in sorted((src / "mods").glob("*.jar")):
        shutil.copy2(jar, mods / jar.name)
        jar_sha1[jar.name] = sha1(jar)

    # ---- configs / scripts: overlay upstream on ours ----
    for d in OVERRIDE_DIRS:
        if (src / d).is_dir():
            shutil.copytree(src / d, ROOT / d, dirs_exist_ok=True)

    # ---- loader version ----
    neoforge = None
    vars_txt = src / "variables.txt"
    if vars_txt.exists():
        m = re.search(r"^MODLOADER_VERSION=(\S+)", vars_txt.read_text(), re.M)
        neoforge = m.group(1).strip('"') if m else None

    # ---- jars -> metadata ----
    packwiz("curseforge", "detect")

    # Map filename -> toml for everything detect produced.
    tomls = {}
    for t in mods.glob("*.pw.toml"):
        text = t.read_text()
        tomls[toml_field(text, "filename")] = (t, text)

    # Which CurseForge projects forbid third-party downloads?
    cf_projects = {}
    for fn, (t, text) in tomls.items():
        if "[update.curseforge]" in text and fn in jar_sha1:
            cf_projects[int(toml_field(text, "project-id"))] = fn
    blocked = set()
    if cf_projects:
        info = http_json(f"{CF}/v1/mods", data={"modIds": list(cf_projects)}, cf=True)["data"]
        blocked = {cf_projects[m["id"]] for m in info if m.get("allowModDistribution") is False}

    # Plus any jars detect couldn't match at all.
    unmatched = {j.name for j in mods.glob("*.jar")}
    need_alt = blocked | unmatched

    # Try Modrinth (exact file by SHA-1) for those.
    mr = {}
    if need_alt:
        mr = http_json(
            f"{MODRINTH}/version_files",
            data={"hashes": [jar_sha1[f] for f in need_alt], "algorithm": "sha1"},
        )
    manual_rows = []
    for fn in sorted(need_alt):
        h = jar_sha1[fn]
        toml_path = tomls.get(fn, (None,))[0]
        if toml_path is None:
            toml_path = mods / (re.sub(r"[^a-z0-9]+", "-", fn.lower().removesuffix(".jar")).strip("-") + ".pw.toml")
        (mods / fn).unlink(missing_ok=True)
        version = mr.get(h)
        file = next((f for f in (version or {}).get("files", []) if f["hashes"]["sha1"] == h), None)
        if file:
            toml_path.write_text(
                f'name = "{toml_path.name.removesuffix(".pw.toml")}"\n'
                f'filename = "{file["filename"]}"\n'
                'side = "both"\n\n[download]\n'
                f'url = "{file["url"]}"\n'
                'hash-format = "sha512"\n'
                f'hash = "{file["hashes"]["sha512"]}"\n\n'
                "[update]\n[update.modrinth]\n"
                f'mod-id = "{version["project_id"]}"\n'
                f'version = "{version["id"]}"\n'
            )
            print(f"  {fn}: using Modrinth")
            continue
        text = tomls.get(fn, (None, ""))[1]
        manual_rows.append({
            "slug": toml_path.name.removesuffix(".pw.toml"),
            "filename": fn,
            "cf_project": toml_field(text, "project-id") or "",
            "cf_file": toml_field(text, "file-id") or "",
            "origin": "upstream",
        })
        toml_path.unlink(missing_ok=True)
        print(f"  {fn}: must be placed on the server by hand")

    # ---- manual-mods.tsv: regenerate upstream rows, keep extra rows ----
    manual_path = ROOT / "manual-mods.tsv"
    fields = ["slug", "filename", "cf_project", "cf_file", "origin"]
    old_rows = []
    if manual_path.exists():
        with open(manual_path, newline="") as f:
            old_rows = list(csv.DictReader(f, delimiter="\t"))
    rows = [r for r in old_rows if r["origin"] == "extra"] + manual_rows
    manual_changed = {(r["slug"], r["filename"]) for r in rows} != {(r["slug"], r["filename"]) for r in old_rows}
    with open(manual_path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)

    # ---- pack.toml version + loader ----
    pack = (ROOT / "pack.toml").read_text()
    m = re.search(r"(\d+\.\d+(?:\.\d+)?)", release["displayName"])
    if m:
        pack = re.sub(r'^version = ".*"$', f'version = "{m.group(1)}"', pack, count=1, flags=re.M)
    if neoforge:
        pack = re.sub(r'^neoforge = ".*"$', f'neoforge = "{neoforge}"', pack, count=1, flags=re.M)
    (ROOT / "pack.toml").write_text(pack)

    packwiz("refresh")
    upstream_path.write_text(json.dumps({
        "project_id": project_id,
        "file_id": release["id"],
        "server_pack_file_id": release["serverPackFileId"],
        "display_name": release["displayName"],
        "file_date": release["fileDate"],
        "neoforge": neoforge,
    }, indent=2) + "\n")
    shutil.rmtree(work, ignore_errors=True)
    set_output(changed="true", manual_changed=str(manual_changed).lower(), version=release["displayName"])


if __name__ == "__main__":
    main()
