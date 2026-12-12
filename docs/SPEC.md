# PBV1 Format Specification

**PBV1** (Paper Backup, Version 1) is a file format that encodes an arbitrary file as a set of
**pure black-and-white QR codes**, prints them on paper, and later recovers the original
**byte for byte** from photographs.

Version: 1.0 · Status: stable (exercised on physical books and frozen)

English | [简体中文](SPEC.zh-CN.md)

---

## 1. Goals and non-goals

| Goals | Non-goals |
|---|---|
| Any binary / any text, recoverable byte for byte | Not chasing maximum density (no custom symbology) |
| Standard QR only (any scanner library can read it) | No encryption (that belongs one layer up, see §7) |
| Blocks are **self-describing**: no separate "manual" file needed | No colour codes (avoids registration error) |
| Recovery still works after losing whole pages | No guarantee for arbitrary print/capture conditions |
| A decoder fits in a few hundred lines | No dependency on a specific cloud service or private key |

**Core trade-off**: do not invent a symbology. Standard QR + an outer erasure code + general
compression is enough, and anyone can read it with an off-the-shelf library — that matters far more
than squeezing in 20% more data.

---

## 2. Layer overview

```
L0  Compression  source file --bz2-9--> payload
L1  Sharding     payload --fixed-size split--> k data blocks
L2  Erasure      k data blocks --Cauchy/GF(256)--> k + m blocks (n total)
L3  Framing      each block + protocol header + CRC32 --> code block
L4  Symbol       each block becomes the byte-mode payload of a QR V40-L
L5  Layout       code symbols arranged into pages for a paper size
```

Decoding is the inverse, and **every layer can be verified independently**.

---

## 3. Compression layer

- Algorithm: **bz2**, compression level 9. A payload starting with `BZh` is treated as a bz2 stream.
- Measured: on long Chinese text, bz2 is a further 8–9% smaller than brotli/xz
  (see `docs/MEASUREMENTS.md`).
- If no compression is wanted, the raw bytes may be stored directly; the decoder detects the `BZh`
  magic, so no extra flag bit is needed.
- Compression is the **only** step that changes the byte length, so the compressed length must be
  recorded.

> Why not zstd/gzip: zstd has no standard-library implementation in Python (adds a dependency),
> and gzip is clearly worse than bz2 on long Chinese text. bz2 is in the standard library, has no
> dependencies, and is optimal for this data shape.

---

## 4. Sharding and erasure layer

### 4.1 Parameters

- `block_size`: net bytes per data block. Default **2800**.
- `k`: number of data blocks, `k = ceil(payload_len / block_size)`.
- `m`: number of parity blocks (redundancy), default **21**.
- `n = k + m`, `n ≤ 255`.

### 4.2 Encoding matrix

Build an `n × k` matrix `G` over GF(256) (primitive polynomial **0x11D**, the same field as QR):

- The first `k` rows are the identity matrix (**systematic**: data block `i` is stored verbatim in
  code block `i`).
- The last `m` rows are Cauchy-type; the coefficient at row `i` (`i ≥ k`) and column `j` is:

```
G[i][j] = α^(255 - log( i XOR j ))
```

where `α` is a primitive element of GF(256), and the `log/exp` tables are generated from 0x11D.

**Why Cauchy**: any submatrix formed by `k` rows is invertible, so **losing any m code blocks is
still recoverable**. It is simpler to implement than a Vandermonde construction and needs no extra
row-operation tricks.

### 4.3 Padding and truncation

```
padded = payload.ljust(k * block_size, 0x00)
data[i] = padded[i*block_size : (i+1)*block_size]
```

The payload length is recorded separately in the protocol header (`length`); after recovery the
output is truncated to `length`, so the zero padding does not affect the result.

---

## 5. Framing layer (code block format)

Each code block is an independent byte string, used directly as the QR payload:

```
Offset  Length  Field
0       4       magic = "PBV1" (0x50 0x42 0x56 0x31)
4       1       index     code block index, 0..n-1
5       1       k         number of data blocks
6       1       n         total number of blocks
7       4       length    payload (compressed) length in bytes, big-endian uint32
11      32      sha256    SHA-256 of the payload (compressed)
43      B       data      this block's data, B = block_size
43+B    4       crc32     CRC-32 (IEEE) over offsets 0 .. 43+B-1, big-endian uint32
```

- **The header is a fixed 43 bytes** (`HEADER.size`), so any language can implement it.
- `index/k/n/length/sha256` make **a single block self-describing**: on reading any one block the
  decoder knows how many blocks the backup has in total, how many are needed, the original length,
  and the fingerprint of the final answer.
- `crc32` protects the whole header plus data, preventing page annotation text that happens to be
  misread as a backup code from polluting recovery.
- All blocks of one backup must agree on `sha256` and `length`; blocks from a different backup must
  be rejected.

**Why CRC-32 rather than something stronger**: QR already carries Reed-Solomon correction of its
own; the CRC here only has to cheaply reject misreads. 32 bits is sufficient and universally
available.

---

## 6. Symbol and layout layer

### 6.1 Symbol

- Symbology: **QR Code, version 40, error correction level L, byte mode**.
- V40 = 177×177 modules; level L byte mode capacity is **2953 bytes**.
- Code block length is `43 + block_size + 4`; the default is `43 + 2800 + 4 = 2847` bytes, leaving
  headroom.
- Do not enable `boost_error` (auto-promoting the EC level makes different implementations produce
  different images for the same payload).

> Why level L (7% correction) rather than H (30%): the outer layer already provides MDS erasure
> coding, so whole-code loss is handled outside and in-code errors by QR itself. Level L fits 2.5×
> more data in the same area, so overall redundancy efficiency is higher.

### 6.2 Module size

- `module_mm` is the **nominal** size; for rendering, round to
  `round(module_mm / 25.4 * dpi)` pixels.
- **The effective size `effective_mm = module_px * 25.4 / dpi` must be written into the artifact
  metadata**, otherwise the nominal and actual values diverge and later test prints are misjudged.
- Minimum 2 pixels. At 600 dpi, 0.212 mm ≈ 5 pixels, which is the most common combination.

### 6.3 Quiet zone

Leave a **4-module** quiet zone on all four sides of every symbol (required by the QR spec); the
quiet zone counts toward the slot size:

```
slot_px = (177 + 2*4) * module_px = 185 * module_px
```

### 6.4 Layout

- Page size is configurable; default **185 × 260 mm** (16K).
- Margins distinguish the binding side (wider inside, narrower outside), and the first page can be
  specified as odd or even.
- The grid divides by whole pixels, avoiding overlap caused by mm/pixel rounding mismatches.
- Each page may print human-readable notes: title, block range, payload SHA-256, blocks needed.
  These notes are **not** part of the protocol and a decoder must not depend on them.

### 6.5 Printing requirements

- Must be **100% / actual size**; never "fit to page".
- Pure black and white, no registration, avoiding colour-channel drift.
- Paper glare significantly reduces small-symbol recognition; measured thresholds are in
  `docs/MEASUREMENTS.md`.

---

## 7. Security and boundaries

- **PBV1 provides no confidentiality.** It is only an encoding format and the symbols are visible
  to the eye. If secrecy is needed, encrypt **before** compression (e.g. `age`, `gpg`) and then
  hand the ciphertext to PBV1.
- **No authenticity.** `sha256` provides integrity checking only (against misassembly and
  truncation), not a signature; anyone who can alter the codes can also alter `sha256`. Add a
  signature externally if tamper-evidence is required.
- **Recovery is not guaranteed.** The reliability of a paper backup depends heavily on paper, ink,
  printer and capture conditions. Important data must be kept in multiple copies; a paper backup
  should only ever be **one of the redundant copies**.

---

## 8. Minimum implementation requirements (interoperability checklist)

A compatible implementation must at least:

1. Read `magic == "PBV1"`, parse the fields per §5, and verify the CRC-32.
2. Reject blocks with `index >= n`, `k > n`, `n > 255`, or `(k-1)*len(data) >= length`.
3. Recover all data blocks from any `≥ k` blocks of the same source, using the matrix in §4.2.
4. Truncate to `length`, verify SHA-256, and decompress bz2 if needed.
5. Generate the matrix by the same rules when encoding — **encoding and decoding must share one
   matrix definition**, otherwise bugs of the "passes without erasures, always fails with them"
   kind are extremely hard to find.

The reference implementation is `pbv1.py` (about 200 lines, standard library + bz2 only).

---

## 9. Version evolution

- The `PBV1` field layout **will not change** once published; any change requires a `PBV2` magic.
- A decoder encountering an unknown magic should ignore that block rather than raise an error, so
  pages mixing old and new versions still work.
