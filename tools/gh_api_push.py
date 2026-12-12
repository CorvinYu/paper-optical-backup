"""绕过 git 传输，用 GitHub API 直接把工作区文件提交到远端。

**为什么存在这个脚本**：在配合某些代理环境的 Windows 机器上，`git push`
可能持续卡死（本机实测：多次重试、调 `http.postBuffer`/`lowSpeedLimit` 均无效，
但 `gh api` 一切正常）。此时可用 Git Data API 手工建 blob/tree/commit，
完全绕开 git 的 HTTP 传输层。

用法（在仓库根目录执行）：

    python tools/gh_api_push.py            # 预览
    python tools/gh_api_push.py --apply    # 实际提交

前置：`gh auth login` 已完成，且能访问 api.github.com。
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

# 与 HEAD 提交对应的改动（相对 HEAD~1）
FILES = [
    "README.md",
    "docs/SYMBOLOGIES.md",
    "lan/.gitignore",
    "lan/README.md",
    "lan/lan-scanner.css",
    "lan/lan-scanner.html",
    "lan/lan-scanner.js",
    "lan/lan_scanner.py",
    "lan/paper_verifier.py",
    "tools/pbv1-core.js",
    "tools/scan.html",
    "tools/scan.js",
    "tools/verify-app.js",
    "tools/verify.html",
    "zxing_decode.py",
]

MESSAGE = """Add LAN/tunnel mobile scanner service and symbology comparison

- lan/: phone-browser scanner. Browser grabs frames, server decodes with
  zxing (jsQR reads 0-1 codes per full page vs zxing's 15 - measured).
  Two modes: Cloudflare-tunnel (no cert needed) and LAN self-signed CA.
- lan/: generic grid preview derived from server total/need instead of the
  hardcoded per-book SHA-256 layout table that silently hid the grid for
  any other backup.
- docs/SYMBOLOGIES.md: QR vs Data Matrix vs Aztec, measured at 600/450/300/
  240 dpi plus real photos.
- zxing_decode.py: CLI decoder using zxing for photos where jsQR struggles.
- Live instance: https://paper.corvinyu.com/ (6 pages, 88/88 blocks, byte-exact)."""


def gh_api(method: str, endpoint: str, payload: dict | None = None, retries: int = 5) -> dict:
    """调用 gh api，遇到网络中断自动重试。

    该代理下连接会间歇性断（表现为 EOF / reset），但重试几乎总能成功。
    """
    cmd = [GH, "api", "--method", method, endpoint]
    temp = None
    last_error = ""
    for attempt in range(1, retries + 1):
        try:
            if payload is not None:
                temp = ROOT / f"_api_payload_{attempt}.json"
                temp.write_text(json.dumps(payload), encoding="utf-8")
                cmd_with_input = cmd + ["--input", str(temp)]
            else:
                cmd_with_input = cmd
            result = subprocess.run(cmd_with_input, capture_output=True, text=True, encoding="utf-8")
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
            print(f"    重试 {attempt}/{retries - 1}（{last_error[:60]}）")
    raise RuntimeError(f"{method} {endpoint} 失败: {last_error}")


def main() -> int:
    apply = "--apply" in sys.argv

    # 1. 当前远端 head
    ref = gh_api("GET", f"/repos/{REPO}/git/ref/heads/{BRANCH}")
    parent = ref["object"]["sha"]
    print(f"远端 head = {parent}")

    # 本地 HEAD 的父提交应当与远端一致，否则说明历史不同步。
    # 已知例外：本脚本自身提交过的内容会让本地与远端产生两条并行的 commit
    # （哈希不同但内容一致），此时可用 --force-parent 跳过这项检查。
    local_head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True
    ).stdout.strip()
    local_parent = subprocess.run(
        ["git", "rev-parse", "HEAD~1"], cwd=ROOT, capture_output=True, text=True
    ).stdout.strip()
    print(f"本地 head = {local_head}")
    if local_parent != parent:
        if "--force-parent" in sys.argv:
            print(f"  本地父提交 {local_parent[:8]} != 远端 {parent[:8]}，已按 --force-parent 继续")
        else:
            print(f"警告：本地父提交 {local_parent[:8]} != 远端 {parent[:8]}，中止")
            print("      若确认两边内容一致（API 直传所致），加 --force-parent 重试")
            return 1

    # 2. 逐文件建 blob
    entries = []
    for rel in FILES:
        path = ROOT / rel
        if not path.is_file():
            print(f"  跳过（不存在）: {rel}")
            continue
        data = path.read_bytes()
        if rel.endswith(".png"):
            blob = gh_api("POST", f"/repos/{REPO}/git/blobs",
                          {"content": base64.b64encode(data).decode(), "encoding": "base64"})
        else:
            blob = gh_api("POST", f"/repos/{REPO}/git/blobs",
                          {"content": data.decode("utf-8"), "encoding": "utf-8"})
        entries.append({"path": rel, "mode": "100644", "type": "blob", "sha": blob["sha"]})
        print(f"  blob {rel} -> {blob['sha'][:10]} ({len(data)} B)")

    if not entries:
        print("没有文件可提交")
        return 1

    if not apply:
        print(f"\n预览：将提交 {len(entries)} 个文件（加 --apply 实际执行）")
        return 0

    # 3. 取父树并合并新增/覆盖
    base_tree = gh_api("GET", f"/repos/{REPO}/git/commits/{parent}")["tree"]["sha"]
    tree = gh_api("POST", f"/repos/{REPO}/git/trees",
                  {"base_tree": base_tree, "tree": entries})
    print(f"tree = {tree['sha'][:10]}")

    # 4. 建 commit
    commit = gh_api("POST", f"/repos/{REPO}/git/commits",
                    {"message": MESSAGE, "tree": tree["sha"], "parents": [parent]})
    print(f"commit = {commit['sha'][:10]}")

    # 5. 移动分支
    gh_api("PATCH", f"/repos/{REPO}/git/refs/heads/{BRANCH}",
           {"sha": commit["sha"], "force": False})
    print(f"\n已推送到 {BRANCH}: https://github.com/{REPO}")

    # 6. 让本地 git 与远端对齐（避免本地再显示 ahead）
    subprocess.run(["git", "fetch", "origin", BRANCH], cwd=ROOT)
    subprocess.run(["git", "reset", "--soft", f"origin/{BRANCH}"], cwd=ROOT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
