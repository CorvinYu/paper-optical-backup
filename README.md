# paper-optical-backup

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab.svg)](https://www.python.org/downloads/)
[![tests](https://github.com/CorvinYu/paper-optical-backup/actions/workflows/tests.yml/badge.svg)](https://github.com/CorvinYu/paper-optical-backup/actions/workflows/tests.yml)
[![format: PBV1](https://img.shields.io/badge/format-PBV1-informational.svg)](docs/SPEC.md)
[![QR V40-L](https://img.shields.io/badge/QR-V40--L-black.svg)](docs/SYMBOLOGIES.md)
[![offline](https://img.shields.io/badge/no%20network%20needed-yes-success.svg)](#limitations-stated-honestly)
[![status: stable](https://img.shields.io/badge/status-stable-brightgreen.svg)](CHANGELOG.md)

**Paper backup of any file, using plain QR codes.** Encode a file into black-and-white QR code
pages, print them on the last few pages of a book, and recover the original — byte for byte —
later with a phone camera.

A 738 KB novel fits in **6 pages** of A4 / 16K paper.

English | [简体中文](README.zh-CN.md)

![Close-up of one code block](docs/images/qr-module-closeup.png)

*Each block is a standard QR V40-L: 177×177 modules, 2,847 bytes of payload.*
*Pure black and white, standard QR only — any barcode library can read it, no custom decoder needed.*

![Six-page overview](docs/images/six-pages-overview.png)

*The full text of "Pride and Prejudice" (738,046 bytes) → 6 pages, 15 blocks per page, 88 blocks total.*
*The page header prints the block range and the payload SHA-256, so you can verify the result immediately.*

```bash
python pbv1_cli.py encode book.txt --module 0.212 -o build/   # write a printable PDF
python pbv1_cli.py decode photos/  --expect book.txt          # recover from photos and verify
```

> **Want to see it work first?**
> - **Scan real paper online**: open <https://paper.corvinyu.com/> on a phone, point it at a printed
>   code page, and download the recovered file once enough blocks are collected
>   (server-side zxing decoding, see [lan/](lan/)).
> - **Run it in the browser**: open [`tools/verify.html`](tools/verify.html) to decode the bundled
>   example pages with jsQR and run the CRC, erasure decoding and SHA-256 checks live.

## What problem does this solve?

Paper books get lost, grow mould, get thrown away. Digital files disappear with a dead drive,
a shut-down cloud service, or a cancelled account. Encoding content into a printable, scannable
code gives a digital file a copy that **depends on no device and no company**: as long as there is
paper, light, and a phone camera, it is still readable decades later.

It is a good fit for:

- Keeping an **important text** alongside a physical book for the long term (genealogy, notes,
  a thesis, a will, key-recovery shares);
- Giving a printed document a self-contained "full text included" backup;
- Having an **offline-readable** fallback for when the network, the power, or every device is gone.

## Why not an existing tool?

Several paper-backup projects already exist (PaperBack, Paperkey, Twibright, and others).
How this one differs:

| | PBV1 |
|---|---|
| Symbology | **Standard QR** (readable by any scanner app or library — no invented symbology) |
| Self-describing | **Every block carries** k, n, length and SHA-256 — no separate instructions needed |
| Page-loss tolerance | Outer Cauchy-type MDS erasure code, **any m blocks may be lost and recovery still succeeds** |
| Dependencies | Python standard library + Pillow/segno/zxingcpp, no cloud service |
| Auditable | Core codec is about 200 lines; protocol in [docs/SPEC.md](docs/SPEC.md) |

The design deliberately **avoids** a custom symbology, colour, and encryption — each of those would
cost the ability for anyone to read it back with off-the-shelf tools.

### Related and prior art

Worth knowing about if you are shopping for a paper-backup tool:

- **PaperBack** (Oleh Yuschuk) — the classic Windows original. Its old home page is gone; the
  maintained way to use the format today is [paperback.rs](https://github.com/J0s3f/paperback.rs),
  a Rust CLI port that reads and writes the same page format. Dense dot-matrix output; needs its
  own decoder.
- [paperbackup](https://github.com/intra2net/paperbackup) — produces a PDF of barcodes, aimed at
  ASCII-armoured GPG/SSH keys. Small payloads only.
- [qr-backup](https://github.com/za3k/qr-backup) — Python, printable QR pages, webcam restore.
  Closest general-purpose alternative; 3 KB/page by default.
- [paperify](https://github.com/alisinabh/paperify) — minimal QR paper backup, shell + qrencode.
- [Papiro](https://github.com/dtonon/papiro) — QR pages from files or directories.
- [qrpack](https://pypi.org/project/qrpack/) — packs a folder into printable QR sheets, verifies
  with SHA-256.
- [hardback](https://pypi.org/project/hardback/0.10.0/) — lays a document out as an EPUB book whose
  content is QR blocks. Conceptually the nearest to this project, but not maintained since 2019.

Compared with all of the above, this project's distinguishing points are the **standard QR
symbology**, **per-block self-description**, and **MDS erasure coding that tolerates losing whole
sheets** — at the cost of lower bytes-per-page than a custom optical format.

## Quick start

```bash
pip install pillow segno zxingcpp

# Generate the code pages (default: 16K paper, 0.212 mm modules, 600 dpi)
python pbv1_cli.py encode myfile.txt -o build/

# Print build/datapages.pdf — always choose "Actual size / 100%"

# Photograph the blocks one by one with a phone, put the photos in a directory
python pbv1_cli.py decode photos/ --expect myfile.txt
```

No data of your own? Verify the whole chain with:

```bash
python pbv1_cli.py selftest --size 200000 --binary
```

## Measured results

| Sample | Source size | After compression | Blocks | Pages |
|---|---:|---:|---:|---:|
| "Pride and Prejudice" (public domain) | 738,046 B | 186,321 B | 88 (k=67, m=21) | **6** |
| Low-redundancy Chinese text | 665,010 B | 74,137 B | 48 | 4 |
| Random binary | 200,000 B | 201,291 B | 93 | 7 |

- All **read back 100%**, byte-for-byte identical; losing an entire page and still recovering was verified.
- Physical print run (0.212 mm modules, 600 dpi): **80/80 codes read back**; losing any one sheet
  is still recoverable.
- **Not yet verified**: rescanning from a bound book. See [docs/MEASUREMENTS.md](docs/MEASUREMENTS.md).

## Parameters

| Parameter | Default | Meaning |
|---|---|---|
| `--module` | 0.212 | Module size in mm. Smaller saves paper but demands more of the printer and camera |
| `--paper` | 16k | `16k` / `a4` / `a5` / `b5` |
| `--parity` | 21 | Number of parity blocks, i.e. how many whole blocks may be lost |
| `--block-size` | 2800 | Net data bytes per block (capped by QR V40-L at 2953 B) |
| `--dpi` | 600 | Print resolution |

## Layout

| Path | Contents |
|---|---|
| `pbv1.py` | Core codec (protocol header, GF(256) erasure coding, compression) |
| `layout.py` | Page layout and printable PDF rendering |
| `scan.py` | Reads blocks back from photos |
| `pbv1_cli.py` | Command-line entry point |
| `lan/` | **Phone scanning service**: browser captures frames → server-side zxing decode → download the recovered file |
| `docs/SPEC.md` | **Format specification** (enough to write an independent implementation) · [中文](docs/SPEC.zh-CN.md) |
| `docs/MEASUREMENTS.md` | Measured data and how to reproduce it |
| `docs/SYMBOLOGIES.md` | **Symbology comparison**: QR / Data Matrix / Aztec, measured |
| `tests/` | Automated verification |
| `vendor/` | Third-party code (jsQR 1.4.0, Apache-2.0), vendored for offline use |
| `examples/` | Sample input and output |

## Limitations, stated honestly

- **Not encrypted.** The codes are visible to the eye; encrypt first if the content is sensitive.
- **Not tamper-proof.** SHA-256 proves integrity, not authenticity.
- **Recovery is not guaranteed.** Paper, ink, printer and camera conditions all matter. A paper
  backup is only **one of several copies** — keep digital copies too.
- Rescanning from a bound book is untested. **Print and test a single sheet** for your target
  paper stock before committing to a full run.

## License

[MIT](LICENSE). The bundled "Pride and Prejudice" sample is public domain (Project Gutenberg edition).

## Provenance

This project was extracted, scrubbed and restructured from a broader study of paper-based optical
backup. The original research retains the full design trade-offs and physical experiment log.
