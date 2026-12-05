#!/usr/bin/env python3
"""Checks Modrinth for newer versions of everything in modpack.json and rewrites the file.

Each mod and shader pack whose download comes from cdn.modrinth.com is matched to the newest
version of its project that supports the pack's game version (and Fabric, for mods). Two optional
fields narrow the choice:

  pin      the version number must contain this ("-0.9." keeps Sodium on 0.9.x)
  channel  "beta" also accepts beta releases, "alpha" accepts everything; releases only by default

  python3 tools/update.py                    rewrite modpack.json, list the changes on stdout
  python3 tools/update.py --summary FILE     also write the changes as Markdown, for the pull request
  python3 tools/update.py --check            download every file and compare it to its sha1 and size
"""

import argparse
import hashlib
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

MANIFEST = Path(__file__).resolve().parent.parent / "modpack.json"
API = "https://api.modrinth.com/v2"
USER_AGENT = "zlp-modpack-updater"
CHANNELS = {"release": {"release"}, "beta": {"release", "beta"}, "alpha": {"release", "beta", "alpha"}}


def get(url):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


def project_of(url):
    """cdn.modrinth.com/data/<project>/versions/<version>/<file>"""
    parts = urllib.parse.urlparse(url)
    if parts.netloc != "cdn.modrinth.com":
        return None
    path = parts.path.split("/")
    return path[2] if len(path) > 2 and path[1] == "data" else None


def newest(project, game_version, loaders, pin, channel):
    query = {"game_versions": json.dumps([game_version])}
    if loaders:
        query["loaders"] = json.dumps(loaders)
    versions = json.loads(get(f"{API}/project/{project}/version?{urllib.parse.urlencode(query)}"))
    allowed = CHANNELS[channel]
    for version in sorted(versions, key=lambda v: v["date_published"], reverse=True):
        if version["version_type"] not in allowed or pin not in version["version_number"]:
            continue
        primary = next((f for f in version["files"] if f["primary"]), version["files"][0])
        return version["version_number"], {
            "file": primary["filename"],
            "url": primary["url"],
            "sha1": primary["hashes"]["sha1"],
            "size": primary["size"],
        }
    return None


def entries(pack):
    for mod in pack["mods"]:
        yield "mod", mod, ["fabric"]
    for shaderpack in pack.get("shaderpacks", []):
        # у шейдеров в модринте лоадеры iris и optifine, нам подходят оба, поэтому не фильтруем
        yield "shaders", shaderpack, None


def update(pack):
    changes = []
    for kind, entry, loaders in entries(pack):
        download = entry.get("download")
        project = download and project_of(download["url"])
        if not project:
            continue
        found = newest(project, pack["game_version"], loaders, entry.get("pin", ""), entry.get("channel", "release"))
        if found is None:
            print(f"warning: {entry['id']} has no version for {pack['game_version']}", file=sys.stderr)
            continue
        version, fresh = found
        if fresh["sha1"] != download["sha1"]:
            changes.append((kind, entry["title"], download["file"], fresh["file"], version))
            entry["download"] = fresh
    return changes


def check(pack):
    broken = 0
    for _, entry, _ in entries(pack):
        download = entry.get("download")
        if not download:
            continue
        body = get(download["url"])
        if hashlib.sha1(body).hexdigest() != download["sha1"] or len(body) != download["size"]:
            print(f"error: {download['file']} does not match its sha1 or size", file=sys.stderr)
            broken += 1
        else:
            print(f"ok: {download['file']}")
    return broken


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--summary", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()

    pack = json.loads(MANIFEST.read_text(encoding="utf-8"))
    if args.check:
        sys.exit(1 if check(pack) else 0)

    changes = update(pack)
    MANIFEST.write_text(json.dumps(pack, ensure_ascii=False, indent="\t") + "\n", encoding="utf-8")
    for kind, title, old, new, version in changes:
        print(f"{kind} {title}: {old} -> {new}")
    if args.summary:
        lines = ["Новые версии на Modrinth для Minecraft " + pack["game_version"] + ":", ""]
        lines += [f"- **{title}** ({'мод' if kind == 'mod' else 'шейдеры'}): `{old}` → `{new}`" for kind, title, old, new, _ in changes]
        lines += ["", "Перед слиянием запусти клиент с этой сборкой и проверь, что игра стартует и шейдеры рисуются.",
                  "После слияния игроки получат обновления при следующем запуске клиента."]
        args.summary.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
