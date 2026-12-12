"""用 zxing 从照片恢复 PBV1 备份。

为什么单独提供这个：浏览器端的 jsQR 在整页小码上几乎读不出来（实测 0–1 个），
而 zxing 在同样画面上能一次读出全部 15 个。如果你的照片质量一般，
用这个脚本比浏览器可靠得多。

用法：

    # 单张照片或整个目录
    python zxing_decode.py photos/ -o recovered.bz2

    # 与原始文件比对
    python zxing_decode.py photos/ --expect original.txt

    # 只统计能读出多少码块，不恢复
    python zxing_decode.py photos/ --count-only
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

from PIL import Image, ImageOps

import pbv1

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp", ".heic"}


def load(path: Path) -> Image.Image:
    with Image.open(path) as raw:
        return ImageOps.exif_transpose(raw).convert("L")


def read_codes(image: Image.Image) -> list[bytes]:
    """zxing 能直接处理整页多码，不需要手工裁切。"""
    import zxingcpp

    out = []
    for barcode in zxingcpp.read_barcodes(image):
        payload = bytes(barcode.bytes)
        if payload:
            out.append(payload)
    return out


def read_rescaled(image: Image.Image) -> list[bytes]:
    """原尺寸读不出来时，试几个缩放倍数。

    这是原研究里验证有效的补救手段：某些打印/拍摄组合下，
    缩小或放大一点反而更容易识别。
    """
    found: dict[bytes, None] = {}
    for payload in read_codes(image):
        found[payload] = None
    if found:
        return list(found)

    for factor in (0.65, 1.5, 0.4, 2.0):
        width = max(1, int(image.width * factor))
        height = max(1, int(image.height * factor))
        resampling = Image.Resampling.LANCZOS if factor > 1 else Image.Resampling.BOX
        resized = image.resize((width, height), resampling)
        for payload in read_codes(resized):
            found[payload] = None
        if found:
            break
    return list(found)


def collect(paths: list[Path], verbose: bool = True) -> tuple[list[bytes], dict]:
    packets: dict[bytes, None] = {}
    report = {"files": 0, "raw_codes": 0, "junk": 0}
    for path in paths:
        try:
            image = load(path)
        except OSError as error:
            if verbose:
                print(f"{path.name}: 无法打开（{error}）")
            continue
        report["files"] += 1
        codes = read_rescaled(image)
        report["raw_codes"] += len(codes)
        valid = 0
        for payload in codes:
            if pbv1.parse_packet(payload) is None:
                report["junk"] += 1
                continue
            packets[payload] = None
            valid += 1
        if verbose:
            print(f"{path.name}: 读出 {len(codes)} 个码，其中有效码块 {valid} 个")
    return list(packets), report


def gather(target: Path) -> list[Path]:
    if target.is_file():
        return [target]
    files = sorted(p for p in target.iterdir() if p.suffix.lower() in IMAGE_SUFFIXES)
    if not files:
        raise FileNotFoundError(f"{target} 下没有图片文件")
    return files


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("target", type=Path, help="照片文件或目录")
    parser.add_argument("-o", "--output", type=Path, default=Path("recovered.bz2"))
    parser.add_argument("--expect", type=Path, default=None, help="与原始文件比对")
    parser.add_argument("--drop-first", type=int, default=0, help="模拟擦除：丢弃前 N 个码块")
    parser.add_argument("--count-only", action="store_true")
    args = parser.parse_args(argv)

    try:
        import zxingcpp  # noqa: F401
    except ImportError:
        print("需要 zxing-cpp：pip install zxing-cpp", file=sys.stderr)
        return 2

    paths = gather(args.target)
    packets, report = collect(paths)
    print(f"\n共 {report['files']} 张照片，读到 {len(packets)} 个不同的有效码块"
          f"（误识别 {report['junk']} 个已忽略）")

    if not packets:
        print("没有可用的码块。可能原因：照片太糊、码太小，或没有对准。", file=sys.stderr)
        return 2

    # 从任意一个码块读出参数，告诉用户还差多少
    parsed = pbv1.parse_packet(packets[0])
    key, _, _ = parsed
    k, n = key["k"], key["n"]
    unique = len({pbv1.parse_packet(p)[1] for p in packets})
    print(f"这份备份共 {n} 个码块，恢复需要 {k} 个；当前已读 {unique} 个")

    if args.count_only:
        return 0 if unique >= k else 1

    try:
        restored = pbv1.recover(packets, drop_first=args.drop_first)
    except pbv1.FormatError as error:
        print(f"恢复失败：{error}", file=sys.stderr)
        print(f"还需补拍 {max(0, k - unique)} 个不同的码块", file=sys.stderr)
        return 2

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(restored)
    from hashlib import sha256
    digest = sha256(restored).hexdigest()
    print(f"\n恢复 {len(restored):,} 字节 -> {args.output}")
    print(f"SHA-256 {digest}")

    if restored[:3] == b"BZh":
        print("这是 bz2 压缩流，解压后才是原始文件：")
        print(f"    python -c \"import bz2,sys;open(r'recovered.out','wb').write(bz2.decompress(open(r'{args.output}','rb').read()))\"")
        if args.expect:
            import bz2
            inner = bz2.decompress(restored)
            expected = sha256(args.expect.read_bytes()).hexdigest()
            matched = sha256(inner).hexdigest() == expected
            print(f"解压后与 {args.expect} 逐字节一致：{'是' if matched else '否'}")
            return 0 if matched else 1
    elif args.expect:
        expected = sha256(args.expect.read_bytes()).hexdigest()
        matched = expected == digest
        print(f"与 {args.expect} 逐字节一致：{'是' if matched else '否'}")
        return 0 if matched else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
