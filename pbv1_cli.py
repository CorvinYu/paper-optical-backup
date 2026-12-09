#!/usr/bin/env python3
"""PBV1 命令行：编码成纸本码页、解码照片、生成自检样张。

示例：

    python pbv1_cli.py encode book.md --module 0.212 --paper 16k -o out/
    python pbv1_cli.py decode photos/ --expect book.md
    python pbv1_cli.py selftest --size 65536
"""

from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

import pbv1
import layout
import scan


def cmd_encode(args) -> int:
    source = Path(args.source).read_bytes()
    packets, info = pbv1.encode_packets(
        source,
        block_size=args.block_size,
        parity=args.parity,
        k=args.k,
        compress=not args.no_compress,
    )
    if info["packet_bytes"] > 2953:
        print(f"警告：单个码块 {info['packet_bytes']} B 超过 QR V40-L 上限 2953 B", file=sys.stderr)
        return 2
    rendered = layout.render_pages(
        packets,
        info,
        module_mm=args.module,
        paper=args.paper,
        dpi=args.dpi,
        margin_mm=args.margin,
        gap_mm=args.gap,
        start=args.start,
        title=args.title,
    )
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    pdf = layout.save_pdf(rendered, out / "datapages.pdf", dpi=args.dpi)
    pngs = layout.save_pngs(rendered, out, dpi=args.dpi)
    summary = {
        **info,
        "pages": rendered["page_count"],
        "per_page": rendered["per_page"],
        "module_mm": args.module,
        "effective_mm": rendered["geometry"]["effective_mm"],
        "paper": args.paper,
        "dpi": args.dpi,
        "columns": rendered["geometry"]["columns"],
        "rows": rendered["geometry"]["rows"],
    }
    (out / "backup-info.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    print(f"\n已生成 {pdf}")
    print(f"已生成 {len(pngs)} 页 PNG 于 {out}")
    print("打印时必须选择「实际大小 / 100%」，不要勾选缩放或适应页面。")
    return 0


def cmd_decode(args) -> int:
    folder = Path(args.photos)
    paths = scan.gather(folder) if folder.is_dir() else [folder]
    packets, report = scan.collect(paths, tiled=not args.no_tiles)
    for line in report:
        print(line)
    try:
        restored = pbv1.recover(packets, drop_first=args.drop_first)
    except pbv1.FormatError as error:
        print(f"恢复失败：{error}", file=sys.stderr)
        return 2
    out = Path(args.output) if args.output else Path("recovered.bin")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(restored)
    digest = sha256(restored).hexdigest()
    print(f"\n恢复 {len(restored):,} 字节 -> {out}")
    print(f"SHA-256 {digest}")
    if args.expect:
        expected = sha256(Path(args.expect).read_bytes()).hexdigest()
        matched = expected == digest
        print(f"与 {args.expect} 逐字节一致：{'是' if matched else '否'}")
        if not matched:
            return 1
    return 0


def cmd_selftest(args) -> int:
    """不依赖任何私有数据：随机生成内容，跑完整 编码 -> 版面 -> 读回 -> 恢复。"""
    import os

    source = os.urandom(args.size) if args.binary else _sample_text(args.size)
    packets, info = pbv1.encode_packets(source, block_size=args.block_size, parity=args.parity)
    rendered = layout.render_pages(
        packets, info, module_mm=args.module, paper=args.paper, dpi=args.dpi
    )
    # 从渲染出的页面 PNG 重新读码，验证版面与编码一致
    import tempfile

    with tempfile.TemporaryDirectory() as temporary:
        directory = Path(temporary)
        layout.save_pngs(rendered, directory, dpi=args.dpi)
        found, _ = scan.collect(scan.gather(directory), tiled=True)
    ok_all = pbv1.recover(found)
    print(f"源 {len(source):,} B -> 载荷 {info['payload_bytes']:,} B，{info['n']} 个码块 / 每页 {rendered['per_page']} 个 / 共 {rendered['page_count']} 页")
    print(f"从页面图读回 {len(found)} 个码块")
    if ok_all != source:
        print("失败：完整读回后内容不一致", file=sys.stderr)
        return 1
    print("完整读回：逐字节一致 ✓")
    if info["parity"]:
        try:
            dropped = pbv1.recover(found, drop_first=info["parity"])
            print(f"丢弃前 {info['parity']} 个码块后仍可恢复：{'是' if dropped == source else '否'}")
        except pbv1.FormatError as error:
            print(f"丢弃测试失败：{error}", file=sys.stderr)
            return 1
    return 0


def _sample_text(size: int) -> bytes:
    """可复现的 UTF-8 样本。

    刻意用**低重复度**的伪随机措辞，而不是把同一句话拼接：真实文档的熵远高于重复串，
    用重复串会压到几百字节，把 k 退化成 1，测不出真实规模下的分块与版面行为。
    """
    import random

    rng = random.Random(20261210)
    words = (
        "纸基 光学 备份 编码 打印 拍照 恢复 纠删 码块 冗余 版面 模块 静区 分辨率 对比度 "
        "扫描 解码 校验 摘要 压缩 分片 装订 书口 页边 试样 阈值 误码 光照 反光 倾斜 "
    ).split()
    parts: list[str] = []
    length = 0
    while length < size:
        sentence = "".join(rng.choice(words) for _ in range(rng.randint(6, 14)))
        line = f"{sentence}。\n"
        parts.append(line)
        length += len(line.encode("utf-8"))
    return "".join(parts).encode("utf-8")[:size]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    encode = sub.add_parser("encode", help="把文件编码成可打印的码页")
    encode.add_argument("source", help="要备份的文件")
    encode.add_argument("-o", "--output", default="build", help="输出目录（默认 build）")
    encode.add_argument("--block-size", type=int, default=2800, help="每码块净数据字节数")
    encode.add_argument("--parity", type=int, default=21, help="校验块数量（冗余）")
    encode.add_argument("--k", type=int, default=None, help="强制指定数据块数")
    encode.add_argument("--module", type=float, default=0.212, help="模块标称尺寸（毫米）")
    encode.add_argument("--paper", default="16k", choices=sorted(layout.PAPER), help="纸型")
    encode.add_argument("--dpi", type=int, default=600)
    encode.add_argument("--margin", type=float, default=14.0, help="页边距（毫米）")
    encode.add_argument("--gap", type=float, default=3.0, help="码间空隙（毫米）")
    encode.add_argument("--start", default="verso", choices=("verso", "recto"), help="首面是偶数页还是奇数页")
    encode.add_argument("--title", default="Paper backup")
    encode.add_argument("--no-compress", action="store_true")
    encode.set_defaults(func=cmd_encode)

    decode = sub.add_parser("decode", help="从照片恢复文件")
    decode.add_argument("photos", help="照片目录或单个图像")
    decode.add_argument("-o", "--output", default="recovered.bin")
    decode.add_argument("--drop-first", type=int, default=0, help="模拟擦除：丢弃前 N 个码块")
    decode.add_argument("--expect", default=None, help="与指定原文件比对")
    decode.add_argument("--no-tiles", action="store_true", help="关闭分区搜码")
    decode.set_defaults(func=cmd_decode)

    selftest = sub.add_parser("selftest", help="随机样本端到端自检")
    selftest.add_argument("--size", type=int, default=65536)
    selftest.add_argument("--binary", action="store_true", help="用随机字节而非文本样本")
    selftest.add_argument("--block-size", type=int, default=2800)
    selftest.add_argument("--parity", type=int, default=21)
    selftest.add_argument("--module", type=float, default=0.212)
    selftest.add_argument("--paper", default="16k", choices=sorted(layout.PAPER))
    selftest.add_argument("--dpi", type=int, default=600)
    selftest.set_defaults(func=cmd_selftest)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
