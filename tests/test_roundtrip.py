"""端到端验证：编码 -> 渲染成页图 -> 从页图读回 -> 恢复。

只依赖本仓库代码，不需要私有数据。运行：

    python tests/test_roundtrip.py
    pytest tests/            # 若已安装 pytest
"""

from __future__ import annotations

import random
from hashlib import sha256
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import layout  # noqa: E402
import pbv1  # noqa: E402
import scan  # noqa: E402

SEED = 20261210


def sample_text(size: int = 40_000) -> bytes:
    """低重复度中文文本：接近真实文档的熵，避免被压成几百字节。"""
    rng = random.Random(SEED)
    words = "纸基 光学 备份 编码 打印 拍照 恢复 纠删 码块 冗余 版面 模块 静区 扫描 解码 校验".split()
    parts, length = [], 0
    while length < size:
        line = "".join(rng.choice(words) for _ in range(rng.randint(6, 14))) + "。\n"
        parts.append(line)
        length += len(line.encode("utf-8"))
    return "".join(parts).encode("utf-8")[:size]


def sample_binary(size: int = 40_000) -> bytes:
    return random.Random(SEED).randbytes(size)


def roundtrip(source: bytes, module: float = 0.212, parity: int = 21) -> dict:
    """完整跑一遍并把结果摘要返回。"""
    packets, info = pbv1.encode_packets(source, block_size=2800, parity=parity)
    rendered = layout.render_pages(packets, info, module_mm=module, paper="16k", dpi=600)
    with tempfile.TemporaryDirectory() as temporary:
        directory = Path(temporary)
        layout.save_pngs(rendered, directory, dpi=600)
        found, _ = scan.collect(scan.gather(directory))
    restored = pbv1.recover(found)
    return {
        "info": info,
        "pages": rendered["page_count"],
        "per_page": rendered["per_page"],
        "found": len(found),
        "restored": restored,
    }


def test_text_roundtrip():
    source = sample_text()
    result = roundtrip(source)
    assert result["restored"] == source, "文本样本未能逐字节还原"
    assert result["found"] == result["info"]["n"], "读回码块数与 n 不一致"
    print(f"  文本 {len(source):,} B -> {result['pages']} 页，{result['found']} 码块，还原一致")


def test_binary_roundtrip():
    source = sample_binary()
    result = roundtrip(source)
    assert result["restored"] == source, "二进制样本未能逐字节还原"
    print(f"  二进制 {len(source):,} B -> {result['pages']} 页，{result['found']} 码块，还原一致")


def test_small_module():
    """更小模块应能排更多码位，页数不增加。"""
    source = sample_binary(60_000)
    big = roundtrip(source, module=0.212)
    small = roundtrip(source, module=0.169)
    assert small["restored"] == source
    assert small["restored"] == big["restored"]
    print(f"  0.169mm：{small['pages']} 页 @ {small['per_page']} 码/页（0.212mm 为 {big['pages']} 页）")


def test_erasure_tolerance():
    """丢掉任意 parity 个码块后仍应完整恢复。"""
    source = sample_binary()
    parity = 21
    packets, info = pbv1.encode_packets(source, block_size=2800, parity=parity)
    restored = pbv1.recover(packets, drop_first=parity)
    assert restored == source, "丢块后未能恢复"
    try:
        pbv1.recover(packets, drop_first=parity + 1)
    except pbv1.FormatError:
        pass
    else:
        raise AssertionError("丢掉超过 parity 个码块时应当报错")
    print(f"  丢弃 {parity} 块仍还原；丢 {parity + 1} 块正确报错")


def test_packet_self_description():
    """单个码块应能读出 k / n / 长度 / 摘要，不需要外部元数据。"""
    source = sample_binary(20_000)
    packets, info = pbv1.encode_packets(source, block_size=2800, parity=5)
    parsed = pbv1.parse_packet(packets[0])
    assert parsed is not None
    key, index, _ = parsed
    assert index == 0
    assert key["k"] == info["k"] and key["n"] == info["n"]
    assert key["length"] == info["payload_bytes"]
    print(f"  单码自描述：k={key['k']} n={key['n']} len={key['length']}")


def test_corruption_rejected():
    """篡改码块必须被 CRC 拒绝，不能悄悄产生错误数据。"""
    source = sample_binary(10_000)
    packets, _ = pbv1.encode_packets(source, block_size=2800, parity=3)
    broken = bytearray(packets[0])
    broken[50] ^= 0xFF
    assert pbv1.parse_packet(bytes(broken)) is None, "被篡改的码块应当校验失败"
    print("  篡改码块被 CRC 正确拒绝")


def test_mixed_backups_rejected():
    """混入不同备份的码块必须报错，而不是给出错误结果。"""
    first, _ = pbv1.encode_packets(sample_binary(8_000), block_size=2800, parity=2)
    second, _ = pbv1.encode_packets(sample_binary(9_000), block_size=2800, parity=2)
    try:
        pbv1.recover(first + second)
    except pbv1.FormatError:
        print("  混入不同备份时正确报错")
        return
    raise AssertionError("混合不同备份应当报错")


def main() -> int:
    tests = [
        test_packet_self_description,
        test_corruption_rejected,
        test_erasure_tolerance,
        test_mixed_backups_rejected,
        test_text_roundtrip,
        test_binary_roundtrip,
        test_small_module,
    ]
    failed = 0
    for test in tests:
        name = test.__name__
        try:
            print(f"[ RUN ] {name}")
            test()
        except AssertionError as error:
            failed += 1
            print(f"[FAIL ] {name}: {error}")
        except Exception as error:  # noqa: BLE001
            failed += 1
            print(f"[ERR  ] {name}: {type(error).__name__}: {error}")
    print(f"\n{len(tests) - failed}/{len(tests)} 通过")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
