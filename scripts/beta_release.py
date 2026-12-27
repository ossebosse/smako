"""Prepare, build and activate a reviewed app-only patch on the existing beta.

Uses the active immutable image and build_source_patch.transplant. No scheduler,
dependency, database schema or configuration changes are supported. See docs/BETA.md.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import re
import subprocess
import zipfile
from pathlib import Path, PurePosixPath

from build_source_patch import transplant
from target_storage import maintain_target

ROOT = Path(__file__).resolve().parents[1]
WORKERS = ROOT / "scripts/beta_release_workers"


def valid_path(path, *, whole=False):
    # --whole-files also replaces the app image's own grocery_data copy.
    roots = ("backend/app/", "grocery_data/") if whole else ("backend/app/",)
    return (
        re.fullmatch(r"[A-Za-z0-9_./-]+", path) is not None
        and not PurePosixPath(path).is_absolute()
        and ".." not in PurePosixPath(path).parts
        and path.startswith(roots)
        and "tests" not in PurePosixPath(path).parts
        and "__pycache__" not in path
        and not path.endswith((".pyc", ".sqlite", ".sqlite3", ".db"))
    )


def sha(data):
    return hashlib.sha256(data).hexdigest()


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args]).decode().strip()


def blob(ref, path):
    result = subprocess.run(
        ["git", "-C", str(ROOT), "show", ref + ":" + path], capture_output=True, check=False
    )
    return result.stdout if result.returncode == 0 else None


def remote(host, code):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.@-]*", host):
        raise ValueError("Use an SSH host alias or user@host, without options")
    return subprocess.check_output(
        [
            "ssh",
            "-T",
            "-o",
            "BatchMode=yes",
            "-o",
            "ServerAliveInterval=15",
            host,
            "sudo -n python3 -u -",
        ],
        input=code.encode(),
    )


# Test-only inputs never reach the running app: the app-only flow patches
# backend/app files onto the active image and does not reinstall packages.
DEV_ONLY_FILES = {"requirements-dev.txt"}
DEV_ONLY_PREFIXES = ("grocery_data/tests/",)
# The Dockerfile uses this lock as a pip constraint for the runtime image. Pure
# additions cannot change which runtime pins resolve (the runtime requirement
# files stay behind the boundary); any removed or changed pin still stops.
ADDITIVE_ONLY_FILES = {"requirements-dev.lock"}


def dev_only_change(path, before, commit):
    if path in DEV_ONLY_FILES or path.startswith(DEV_ONLY_PREFIXES):
        return True
    if path in ADDITIVE_ONLY_FILES:
        old, new = blob(before, path), blob(commit, path)
        if old is None or new is None:
            return False
        old_lines = [line for line in old.decode().splitlines() if line.strip()]
        new_lines = [line for line in new.decode().splitlines() if line.strip()]
        remaining = iter(new_lines)
        # Every previous line must survive unchanged and in order.
        return all(any(line == candidate for candidate in remaining) for line in old_lines)
    return False


def imports_only_unchanged(old, new, modules):
    """True when the lines that use the kept grocery modules are unchanged."""

    def uses(text):
        return sorted(line for line in text.decode().splitlines()
                      if any(m in line for m in modules))

    return uses(old) == uses(new)


WHOLE_ROOTS = ("backend/app", "grocery_data")
_INVENTORY = """import subprocess,json
code="import hashlib,json;from pathlib import Path;r=Path('/srv/app');print(json.dumps({str(p.relative_to(r)):hashlib.sha256(p.read_bytes()).hexdigest() for d in ROOTS for p in (r/d).rglob('*') if p.is_file() and '__pycache__' not in p.parts and 'tests' not in p.parts and p.suffix!='.pyc'}))"
x=json.loads(subprocess.check_output(['docker','inspect','smako-app-1']))[0]
files=json.loads(subprocess.check_output(['docker','exec','smako-app-1','python','-c',code]))
print(json.dumps({'image':x['Image'],'files':files}))
"""


def prepare_whole(args, before, commit):
    """The app image's backend/app and grocery_data become exactly the commit's files.

    Owner decision 2026-12-06 ("Beta should run main"): the app image keeps an
    older grocery copy, and main's app code needs main's grocery code. Every
    runtime file that differs is replaced by the committed bytes; its live hash
    is the build's precondition. Dependencies and the Dockerfile still stop, and
    so does a runtime file the commit does not have.
    """
    boundary = [p for p in git("diff", "--name-only", before, commit, "--", "Dockerfile",
                                 "*requirements*").splitlines()
                if not (p.startswith("backend/app/") and p.endswith(".py"))
                and not dev_only_change(p, before, commit)]
    if boundary:
        raise ValueError("Dependencies changed: use a separately reviewed full release: "
                         + "\n".join(boundary))
    live = json.loads(remote(args.host, _INVENTORY.replace("ROOTS", repr(list(WHOLE_ROOTS)))))
    wanted = {p for p in git("ls-tree", "-r", "--name-only", commit, "--", *WHOLE_ROOTS).splitlines()
              if valid_path(p, whole=True) and not p.endswith((".pyc",))}
    extra = sorted(p for p in live["files"] if p not in wanted)
    deleted = []
    if getattr(args, "delete_removed", False):
        # Only what Git removed between the two commits, and only while the running
        # file is exactly the one that was removed. Anything else still stops.
        deleted = [p for p in extra if valid_path(p, whole=True) and blob(commit, p) is None
                   and (old := blob(before, p)) is not None and live["files"][p] == sha(old)]
        extra = [p for p in extra if p not in deleted]
    if extra:
        raise ValueError("Runtime files the commit does not have (--delete-removed takes only files Git removed): "
                         + ", ".join(extra[:20]))
    files, hashes = {}, {}
    for path in sorted(wanted):
        mode = git("ls-tree", commit, "--", path).split(" ", 1)[0]
        if mode not in ("100644", "100755"):
            raise ValueError("Symlinks require a separate release: " + path)
        new = blob(commit, path)
        if live["files"].get(path) == sha(new):
            continue
        files[path] = new
        hashes[path] = {"before": live["files"].get(path), "after": sha(new)}
    for path in deleted:
        hashes[path] = {"before": live["files"][path], "after": None}
    if not hashes:
        raise ValueError("The app image already has the commit's files")
    return live["image"], files, hashes


def prepare(args):
    before = git("rev-parse", "--verify", args.from_commit + "^{commit}")
    commit = git("rev-parse", "--verify", args.commit + "^{commit}")
    subprocess.run(
        ["git", "-C", str(ROOT), "merge-base", "--is-ancestor", before, commit], check=True
    )
    if getattr(args, "whole_files", False):
        image, files, hashes = prepare_whole(args, before, commit)
        return _write_package(args, before, commit, image, files, hashes, whole=True)
    paths = sorted(
        set(git("diff", "--name-only", before, commit, "--", "backend/app/").splitlines())
    )
    if not paths:
        raise ValueError("No app changes: no deployment is needed for this commit range")
    # Opt-in: grocery Python modules that were delivered to the scheduler stay
    # as they are in the app image. The app image keeps its own grocery copy, so
    # these are not packaged; the review lists them. A changed app file that
    # imports one of them still stops, so new app code never meets old grocery
    # code it was not run against. Grocery requirements and data still stop.
    grocery = sorted(
        p for p in git("diff", "--name-only", before, commit, "--", "grocery_data/app/").splitlines()
        if p.endswith(".py")
    ) if getattr(args, "keep_app_grocery", False) else []
    if grocery:
        modules = {p[:-3].replace("/", ".").removesuffix(".__init__") for p in grocery}
        for path in paths:
            if not path.endswith(".py"):
                continue
            old, new = blob(before, path), blob(commit, path)
            if new is None:
                continue
            imported = set(re.findall(r"grocery_data\.app(?:\.[A-Za-z_][A-Za-z0-9_]*)+", new.decode()))
            if imported & modules and (old is None or not imports_only_unchanged(old, new, modules)):
                raise ValueError(
                    "Changed app code imports grocery code kept at the app image version: " + path
                )
    if not all(valid_path(p) for p in paths):
        raise ValueError("Unsafe or unsupported app path")
    boundary_candidates = git(
        "diff",
        "--name-only",
        before,
        commit,
        "--",
        "Dockerfile",
        "*requirements*",
        "grocery_data",
        "deploy",
    ).splitlines()
    # The broad requirements glob also matches application modules such as
    # content_pack_requirements.py. They are reviewed app code, not dependency
    # manifests. The documented environment example is never installed by this
    # app-only flow; the active environment is preserved and checked at swap.
    boundary = [p for p in boundary_candidates
                if not (p.startswith("backend/app/") and p.endswith(".py"))
                and p not in grocery
                and p != "deploy/.env.production.example"
                and not dev_only_change(p, before, commit)]
    if boundary:
        raise ValueError(
            "Dependencies/schema/compose changed: use a separately reviewed full release: "
            + "\n".join(boundary)
        )
    for path in paths:
        mode = git("ls-tree", commit, "--", path).split(" ", 1)[0]
        if mode not in ("100644", "100755"):
            raise ValueError("Deleted files and symlinks require a separate release: " + path)
    args.workdir.mkdir(parents=True, exist_ok=False)
    args.workdir_made = True
    code = """import subprocess,json,base64
paths=PATHS
x=json.loads(subprocess.check_output(['docker','inspect','smako-app-1']))[0]
files={}
for p in paths:
 r=subprocess.run(['docker','exec','smako-app-1','python','-c',
  "from pathlib import Path;import sys;p=Path(sys.argv[1]);sys.stdout.buffer.write(p.read_bytes()) if p.is_file() else sys.exit(3)",'/srv/app/'+p],capture_output=True)
 if r.returncode not in (0,3): raise RuntimeError('Unable to read runtime file')
 files[p]=base64.b64encode(r.stdout).decode() if r.returncode==0 else None
print(json.dumps({'image':x['Image'],'files':files}))
""".replace("PATHS", repr(paths))
    live = json.loads(remote(args.host, code))
    files, hashes = {}, {}
    for path in paths:
        base = base64.b64decode(live["files"][path]) if live["files"][path] is not None else None
        old, new = blob(before, path), blob(commit, path)
        patched = transplant(base, old, new)
        if patched != new:
            raise ValueError(
                "Runtime differs from tested Git candidate; resolve explicitly: " + path
            )
        if patched == base:
            continue
        files[path] = patched
        hashes[path] = {"before": sha(base) if base is not None else None, "after": sha(patched)}
    if not files:
        raise ValueError("All selected app changes are already active")
    return _write_package(args, before, commit, live["image"], files, hashes,
                          grocery=grocery)


def _write_package(args, before, commit, image, files, hashes, *, grocery=(), whole=False):
    if not getattr(args, "workdir_made", False):
        args.workdir.mkdir(parents=True, exist_ok=False)
    manifest = {
        "commit": commit,
        "from_commit": before,
        "base_image": image,
        "files": hashes,
        "unresolved": [],
    }
    if grocery:
        manifest["grocery_kept_at_app_image"] = grocery
    if whole:
        manifest["whole_files"] = True
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as archive:
        for path, content in sorted(files.items()):
            archive.writestr(path, content)
        archive.writestr("PATCH-REVIEW.json", json.dumps(manifest, indent=2))
    archive = data.getvalue()
    release = "app-" + commit[:12] + "-" + sha(archive)[:8]
    config = {
        "release": release,
        "host": args.host,
        "review": manifest,
        "package_sha256": sha(archive),
    }
    (args.workdir / "candidate.zip").write_bytes(archive)
    (args.workdir / "review.json").write_text(json.dumps(config, indent=2) + "\n", encoding="utf8")
    print(
        json.dumps(
            {
                "status": "prepared",
                "release": release,
                "files": list(files),
                "deleted": [p for p, entry in hashes.items() if entry["after"] is None],
                "review": str(args.workdir / "review.json"),
            },
            indent=2,
        )
    )


def execute(args):
    config = json.loads((args.workdir / "review.json").read_text(encoding="utf8"))
    if not re.fullmatch(r"app-[0-9a-f]{12}-[0-9a-f]{8}", config["release"]):
        raise ValueError("Invalid release identity")
    whole = bool(config["review"].get("whole_files"))
    if not all(valid_path(p, whole=whole) for p in config["review"]["files"]):
        raise ValueError("Invalid manifest paths")
    if args.command == "build":
        data = (args.workdir / "candidate.zip").read_bytes()
        if sha(data) != config["package_sha256"]:
            raise ValueError("Package checksum changed")
        config["archive"] = base64.b64encode(data).decode()
    else:
        if not args.checks_passed:
            raise ValueError("Verify the built candidate first; see docs/BETA.md (--checks-passed)")
        config["expected_candidates"] = json.loads(
            (args.workdir / "build.json").read_text(encoding="utf8")
        )
    # Reclaim expired owned data before allocating a build or recovery copy.
    # This uses the installed scheduler's environment and existing operation
    # lease, including on targets predating the periodic retention hook.
    storage = maintain_target(config["host"], apply=True)
    (args.workdir / ("storage-before-" + args.command + ".json")).write_text(
        json.dumps(storage, indent=2) + "\n", encoding="utf8")
    if storage["status"] != "complete":
        raise RuntimeError("Target retention blocked; inspect storage receipt before release")
    code = (
        "CONFIG="
        + repr(config)
        + "\n"
        + (WORKERS / "image_retention.py").read_text(encoding="utf8")
        + "\n"
        + (WORKERS / "image_config.py").read_text(encoding="utf8")
        + "\n"
        + (WORKERS / "prepared_lists.py").read_text(encoding="utf8")
        + "\n"
        + (WORKERS / (args.command + ".py")).read_text(encoding="utf8")
    )
    # Workers print stages as they happen. Keep their final JSON as the portable
    # release receipt; no credentials, compose environment or private rows leave the host.
    host = config["host"]
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.@-]*", host):
        raise ValueError("Invalid SSH host")
    with subprocess.Popen(
        [
            "ssh",
            "-T",
            "-o",
            "BatchMode=yes",
            "-o",
            "ServerAliveInterval=15",
            host,
            "sudo -n python3 -u -",
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf8",
    ) as process:
        process.stdin.write(code)
        process.stdin.close()
        last = None
        for line in process.stdout:
            row = json.loads(line)
            print(
                json.dumps(
                    {
                        k: v
                        for k, v in row.items()
                        if k in ("stage", "status", "at", "existing_state_preserved")
                    }
                ),
                flush=True,
            )
            last = row
        if process.wait() != 0:
            raise RuntimeError("Remote step failed; inspect server evidence before retrying")
    (args.workdir / (args.command + ".json")).write_text(
        json.dumps(last, indent=2) + "\n", encoding="utf8"
    )
    if args.command == "activate":
        storage = maintain_target(config["host"], apply=True)
        (args.workdir / "storage-after-activate.json").write_text(
            json.dumps(storage, indent=2) + "\n", encoding="utf8")
        if storage["status"] != "complete":
            raise RuntimeError("App activated, but retention blocked; inspect activation and storage receipts")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    prep = sub.add_parser("prepare", help="Read active app and package Git changes; no deployment")
    prep.add_argument("--from-commit", required=True, help="Last deployed app source commit")
    prep.add_argument("--commit", default="main")
    prep.add_argument("--host", default="smako")
    prep.add_argument("--workdir", type=Path, required=True, help="New, empty output directory")
    prep.add_argument(
        "--keep-app-grocery",
        action="store_true",
        help="Allow grocery_data/app Python changes already delivered to the scheduler; "
        "the app image keeps its own grocery copy",
    )
    prep.add_argument(
        "--whole-files",
        action="store_true",
        help="Make the app image's backend/app and grocery_data exactly the commit's files "
        "(whole files, live hashes bound); dependencies still stop, and deletions without --delete-removed",
    )
    prep.add_argument(
        "--delete-removed",
        action="store_true",
        help="With --whole-files: also remove runtime files that Git removed between the "
        "two commits, bound to their live hashes",
    )
    for name in ("build", "activate"):
        command = sub.add_parser(name)
        command.add_argument("--workdir", type=Path, required=True)
        if name == "activate":
            command.add_argument(
                "--checks-passed",
                action="store_true",
                help="Candidate has passed the documented release checks",
            )
    args = parser.parse_args()
    if args.command == "prepare":
        prepare(args)
    else:
        execute(args)


if __name__ == "__main__":
    main()
