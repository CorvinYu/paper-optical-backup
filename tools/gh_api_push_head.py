"""Push the local HEAD commit to GitHub via the Git Data API.

Why this exists: on this machine `git push` hangs indefinitely (verified again:
a --dry-run produced no output for 120 s). `gh api` works fine through the same
proxy, so we build the commit server-side instead of using git's HTTP transport.

Unlike tools/gh_api_push.py (a one-off with a hardcoded file list), this script
derives the file list from the local commit diff, so it can be reused.

Usage, from the repository root:

    python tools/gh_api_push_head.py            # preview
    python tools/gh_api_push_head.py --apply    # commit and move the branch
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
import subprocess
import sys
import time

REPO = "CorvinYu/paper-optical-backup"
BRANCH = "main"
GH = r"C:\Program Files\GitHub CLI\gh.exe"
ROOT = Path(__file__).resolve().parent.parent

# Files larger than this go up as base64; the API also accepts raw utf-8 text.
BINARY_SUFFIXES = {".png", ".pdf", ".jpg", ".jpeg", ".zip", ".bin", ".gz", ".bz2"}


def git(*args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(ROOT), *args], capture_output=True, text=True, encoding="utf-8"
    )
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {result.stderr.strip()[:300]}")
    return result.stdout


def gh_api(method: str, endpoint: str, payload: dict | None = None, retries: int = 5) -> dict:
    """Call gh api with retries; this proxy drops connections intermittently."""
    cmd = [GH, "api", "--method", method, endpoint]
    temp: Path | None = None
    last_error = ""
    for attempt in range(1, retries + 1):
        try:
            if payload is not None:
                temp = ROOT / f"_api_payload_{attempt}.json"
                temp.write_text(json.dumps(payload), encoding="utf-8")
                call = cmd + ["--input", str(temp)]
            else:
                call = cmd
            result = subprocess.run(call, capture_output=True, text=True, encoding="utf-8")
            if result.returncode == 0:
                return json.loads(result.stdout) if result.stdout.strip() else {}
            last_error = (result.stderr or result.stdout or "").strip()[:300]
        except Exception as error:  # noqa: BLE001
            last_error = str(error)[:300]
        finally:
            if temp and temp.exists():
                temp.unlink()
                temp = None
        if attempt < retries:
            time.sleep(1.5 * attempt)
            print(f"    retry {attempt}/{retries - 1} ({last_error[:60]})")
    raise RuntimeError(f"{method} {endpoint} failed: {last_error}")


def changed_paths() -> tuple[list[str], list[str]]:
    """Return (changed, deleted) paths in HEAD relative to its parent.

    Renames appear as R<score>\t<old>\t<new>. git only records the new path, so
    the old one has to be removed from the tree explicitly or it lingers on the
    remote forever (the tree here starts from the previous tree, not from git).
    """
    names = [line for line in git("diff", "--name-status", "HEAD~1", "HEAD").splitlines() if line.strip()]
    changed, deleted = [], []
    for line in names:
        parts = line.split("\t")
        status = parts[0]
        if status.startswith("R") and len(parts) >= 3:
            deleted.append(parts[1])
            changed.append(parts[2])
        elif status.startswith("D"):
            deleted.append(parts[1])
        else:
            changed.append(parts[1])
    return changed, deleted


def main() -> int:
    apply_changes = "--apply" in sys.argv
    message = git("log", "-1", "--pretty=%B").strip()
    head = git("rev-parse", "HEAD").strip()
    print(f"local HEAD    = {head[:10]}")
    print(f"message       = {message.splitlines()[0]}")

    ref = gh_api("GET", f"/repos/{REPO}/git/ref/heads/{BRANCH}")
    parent = ref["object"]["sha"]
    print(f"remote head   = {parent[:10]}")

    changed, deleted = changed_paths()
    print(f"changed files = {len(changed)}  deleted = {len(deleted)}")
    for path in changed:
        print(f"  M {path}")

    entries = []
    for rel in changed:
        path = ROOT / rel
        if not path.is_file():
            print(f"  skip (missing) {rel}")
            continue
        data = path.read_bytes()
        if path.suffix.lower() in BINARY_SUFFIXES:
            blob = gh_api(
                "POST",
                f"/repos/{REPO}/git/blobs",
                {"content": base64.b64encode(data).decode(), "encoding": "base64"},
            )
        else:
            blob = gh_api(
                "POST",
                f"/repos/{REPO}/git/blobs",
                {"content": data.decode("utf-8"), "encoding": "utf-8"},
            )
        entries.append({"path": rel, "mode": "100644", "type": "blob", "sha": blob["sha"]})
        print(f"    blob {rel} -> {blob['sha'][:10]} ({len(data)} B)")

    for rel in deleted:
        # A null sha removes the path from the tree.
        entries.append({"path": rel, "mode": "100644", "type": "blob", "sha": None})
        print(f"    rm   {rel}")

    if not entries:
        print("nothing to push")
        return 1

    if not apply_changes:
        print(f"\npreview: would commit {len(entries)} entries (pass --apply to push)")
        return 0

    base_tree = gh_api("GET", f"/repos/{REPO}/git/commits/{parent}")["tree"]["sha"]
    tree = gh_api("POST", f"/repos/{REPO}/git/trees", {"base_tree": base_tree, "tree": entries})
    print(f"tree          = {tree['sha'][:10]}")

    commit = gh_api(
        "POST",
        f"/repos/{REPO}/git/commits",
        {"message": message, "tree": tree["sha"], "parents": [parent]},
    )
    print(f"commit        = {commit['sha'][:10]}")

    gh_api(
        "PATCH",
        f"/repos/{REPO}/git/refs/heads/{BRANCH}",
        {"sha": commit["sha"], "force": False},
    )
    print(f"\npushed to {BRANCH}: https://github.com/{REPO}")

    # Realign local git so it stops reporting "ahead by N".
    subprocess.run(["git", "-C", str(ROOT), "fetch", "origin", BRANCH], capture_output=True)
    subprocess.run(["git", "-C", str(ROOT), "reset", "--soft", f"origin/{BRANCH}"], capture_output=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
