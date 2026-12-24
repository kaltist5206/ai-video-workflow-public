"""Create the official windows-fix bundle from the packaged Windows ZIP, never a live install."""

import argparse
import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

from workflow.desktop_update import MANIFEST, REQUIRED, allowed, manifest, sha


def release_files(files, minimum):
    if not REQUIRED <= files.keys():
        raise ValueError("Missing desktop application files")
    version = json.loads(files["microcourse_workflow_v1.json"])["version"]
    # Validate against the packaged list without executing application code from the archive.
    from tools.build_removal import released_manifest

    inventory = released_manifest(files["uninstall.py"])
    if any(not allowed(k) or sha(v) != inventory.get(k) for k, v in files.items()):
        raise ValueError("Unexpected or modified application file")
    meta = manifest(files, version, minimum)
    return {
        **files,
        MANIFEST: json.dumps(
            meta, sort_keys=True, ensure_ascii=False, indent=2
        ).encode(),
    }


def build(archive, base, out, minimum):
    def read(src):
        with ZipFile(src) as z:
            data = {}
            runtime = {}
            for row in z.infolist():
                if row.is_dir():
                    continue
                key = row.filename.split("/", 1)[1]
                if key.startswith("runtime/"):
                    runtime[key] = sha(z.read(row))
                else:
                    data[key] = z.read(row)
            if not runtime or "runtime/python.exe" not in runtime:
                raise ValueError("Expected the original portable ZIP")
            return data, runtime

    files, runtime = read(archive)
    prior, old_runtime = read(base)
    if runtime != old_runtime or set(prior) - set(files):
        raise ValueError(
            "Runtime or file layout changed. Build a full distribution instead."
        )
    # Retain all application code. Skip identical illustration sheets.
    for key in prior:
        if key.startswith("web/art/") and prior[key] == files[key]:
            del files[key]
    payload = release_files(files, minimum)
    with ZipFile(out, "w", ZIP_DEFLATED) as z:
        for key in sorted(payload):
            z.writestr("windows-fix/" + key, payload[key])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for option in ("archive", "base", "out"):
        cli.add_argument("--" + option, type=Path, required=True)
    cli.add_argument("--minimum", required=True)
    args = cli.parse_args()
    build(args.archive, args.base, args.out, args.minimum)
