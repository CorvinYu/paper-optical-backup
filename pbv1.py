"""PBV1 —— 纸基光学备份的编解码核心。

设计要点（与规范 docs/SPEC.md 对应）：

- 码块自描述：每个 QR 头部携带 magic / 序号 / k / n / 原始长度 / SHA-256，
  因此解码端只要读到任意 k 个有效码，无需外部元数据即可恢复。
- 外层纠删：GF(256) 上的 Cauchy 型 MDS 校验行，任意 k 个码块可恢复。
- 内层纠错：交给 QR 自身的 Reed-Solomon（V40-L）。
- 压缩：默认 bz2-9，对中文长文本优于 brotli/xz（见 docs/MEASUREMENTS.md）。

本模块不依赖 numpy；只做纯字节运算，便于嵌入与审计。
"""

from __future__ import annotations

import bz2
from hashlib import sha256
import struct
import zlib

MAGIC = b"PBV1"
HEADER = struct.Struct(">4sBBBI32s")  # magic, index, k, n, source_len, sha256

# GF(256) 本原多项式 0x11d（与 QR 码使用的域一致）
_PRIMITIVE = 0x11D


def _build_field_tables():
    logarithms = [0] * 256
    powers: list[int] = []
    value = 1
    for index in range(255):
        logarithms[value] = index
        powers.append(value)
        value <<= 1
        if value & 0x100:
            value ^= _PRIMITIVE
    powers *= 2
    products = tuple(
        bytes(
            0 if not a or not b else powers[logarithms[a] + logarithms[b]]
            for b in range(256)
        )
        for a in range(256)
    )
    return logarithms, powers, products


LOG, EXP, PRODUCTS = _build_field_tables()


class FormatError(ValueError):
    """码块头部不合法或参数不自洽。"""


def matrix_row(index: int, k: int) -> list[int]:
    """编码矩阵第 index 行（k 列）。

    前 k 行是单位阵（系统化：数据块原样存放）；
    第 k..n-1 行是 Cauchy 型校验行，系数为 index ^ j 在 GF(256) 中的乘法逆元。
    任意 k 行构成可逆方阵，因此丢任意 n-k 个码块仍可恢复。
    """
    if not 0 <= index < 255:
        raise FormatError("行号越界")
    if index < k:
        return [int(index == j) for j in range(k)]
    return [EXP[255 - LOG[index ^ j]] for j in range(k)]


def _combine(parts: list[bytes], coefficients: list[int], size: int) -> bytes:
    accumulator = 0
    for part, coefficient in zip(parts, coefficients):
        if coefficient:
            accumulator ^= int.from_bytes(part.translate(PRODUCTS[coefficient]), "big")
    return accumulator.to_bytes(size, "big")


def plan(source_length: int, block_size: int, parity: int = 0, k: int | None = None) -> tuple[int, int]:
    """决定 (k, n)。k 为数据块数，n 为总块数。"""
    if block_size < 1:
        raise FormatError("block_size 必须为正")
    if k is None:
        k = max(1, -(-source_length // block_size))
    n = k + parity
    if k < 1 or n > 255:
        raise FormatError(f"码块划分不可用：k={k}, n={n}（n 上限 255）")
    if (k - 1) * block_size >= source_length:
        raise FormatError("k 过大：存在用不到的数据块")
    if source_length > k * block_size:
        raise FormatError("k 过小：数据装不下")
    return k, n


def encode_packets(
    source: bytes,
    block_size: int,
    parity: int = 0,
    k: int | None = None,
    compress: bool = True,
) -> tuple[list[bytes], dict]:
    """把源文件编码成 n 个自描述码块。

    返回 (packets, info)。packets[i] 即第 i 个 QR 的载荷字节。
    """
    body = bz2.compress(source, compresslevel=9) if compress else source
    k, n = plan(len(body), block_size, parity, k)
    padded = body.ljust(k * block_size, b"\0")
    data = [padded[offset : offset + block_size] for offset in range(0, k * block_size, block_size)]
    digest = sha256(body).digest()
    packets = []
    for index in range(n):
        part = data[index] if index < k else _combine(data, matrix_row(index, k), block_size)
        packet = HEADER.pack(MAGIC, index, k, n, len(body), digest) + part
        packets.append(packet + struct.pack(">I", zlib.crc32(packet)))
    info = {
        "source_bytes": len(source),
        "payload_bytes": len(body),
        "k": k,
        "n": n,
        "parity": n - k,
        "block_size": block_size,
        "packet_bytes": len(packets[0]),
        "compressed": compress,
        "sha256": sha256(source).hexdigest(),
    }
    return packets, info


def parse_packet(packet: bytes) -> tuple[dict, int, bytes] | None:
    """校验并拆解一个码块。CRC、magic 或参数不自洽则返回 None。"""
    if len(packet) <= HEADER.size + 4 or not packet.startswith(MAGIC):
        return None
    if zlib.crc32(packet[:-4]) != int.from_bytes(packet[-4:], "big"):
        return None
    _, index, k, n, length, digest = HEADER.unpack_from(packet)
    part = packet[HEADER.size : -4]
    if not (index < n and 1 <= k <= n <= 255 and (k - 1) * len(part) < length <= k * len(part)):
        return None
    return {"k": k, "n": n, "length": length, "digest": digest, "block_size": len(part)}, index, part


def recover(packets: list[bytes], drop_first: int = 0) -> bytes:
    """从任意 >= k 个码块恢复原始源文件字节。

    同一份备份的码块必须全部来自同一次编码（由 SHA-256 与参数一致性保证）。
    drop_first 用于**模拟擦除**：按序号排序后跳过最前面若干个，
    这在验证"缺整页仍可恢复"时直接可用。
    """
    grouped: dict[tuple, dict[int, bytes]] = {}
    for packet in packets:
        parsed = parse_packet(packet)
        if parsed is None:
            continue
        key, index, part = parsed
        grouped.setdefault((key["digest"], key["k"], key["n"], key["length"]), {})[index] = part
    if not grouped:
        raise FormatError("没有可用的有效码块")
    if len(grouped) > 1:
        raise FormatError("混入了不同备份的码块")
    digest, k, n, length = next(iter(grouped))
    parts = grouped[(digest, k, n, length)]
    selected = {i: parts[i] for i in sorted(parts)[drop_first:]}
    if len(selected) < k:
        raise FormatError(f"码块不足：需要 {k} 个，实际 {len(selected)} 个（缺 {k - len(selected)} 个）")

    indices = sorted(selected)[:k]
    size = len(selected[indices[0]])
    matrix = [matrix_row(i, k) for i in indices]
    data = [int.from_bytes(selected[i], "big") for i in indices]
    for column in range(k):
        pivot = next((r for r in range(column, k) if matrix[r][column]), None)
        if pivot is None:
            raise FormatError("编码矩阵不可逆")
        if pivot != column:
            matrix[column], matrix[pivot] = matrix[pivot], matrix[column]
            data[column], data[pivot] = data[pivot], data[column]
        inverse = EXP[255 - LOG[matrix[column][column]]]
        matrix[column] = [PRODUCTS[inverse][a] for a in matrix[column]]
        data[column] = int.from_bytes(
            data[column].to_bytes(size, "big").translate(PRODUCTS[inverse]), "big"
        )
        for row in range(k):
            if row == column or not matrix[row][column]:
                continue
            factor = PRODUCTS[matrix[row][column]]
            matrix[row] = [a ^ factor[b] for a, b in zip(matrix[row], matrix[column])]
            data[row] ^= int.from_bytes(
                data[column].to_bytes(size, "big").translate(factor), "big"
            )
    body = b"".join(row.to_bytes(size, "big") for row in data)[:length]
    if sha256(body).digest() != digest:
        raise FormatError("载荷 SHA-256 校验失败：码块可能来自不同版本或被篡改")
    if body.startswith(b"BZh"):
        return bz2.decompress(body)
    return body
