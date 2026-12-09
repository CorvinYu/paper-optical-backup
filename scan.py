"""PBV1 扫描端：从照片 / PDF 页图中读回码块并恢复原始文件。

要点：
- 载荷是任意二进制，必须取二维码的**原始字节**（zxingcpp 的 `bytes`），
  绝不能用解码出的文本（会被字符集转换破坏）。
- 一页中可以有多张码；分区裁切可提升远处小码的识别率。
- 支持"模拟擦除"：丢弃前 N 个码块，直接验证缺页容错。
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterator

from PIL import Image, ImageOps

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}
PDF_SUFFIXES = {".pdf"}


def _pdf_pages(path: Path) -> Iterator[Image.Image]:
    """逐页渲染 PDF。

    备份常以 PDF 形态存放（本仓库的 examples/ 就是这样），
    直接支持 PDF 可以省掉"先导出 PNG"这一步。
    """
    try:
        import pypdfium2 as pdfium
    except ImportError:
        raise RuntimeError(
            f"{path.name} 是 PDF，读取需要 pypdfium2：pip install pypdfium2"
        ) from None
    document = pdfium.PdfDocument(str(path))
    try:
        for index in range(len(document)):
            yield document[index].render(scale=4).to_pil().convert("L")
    finally:
        document.close()


def _load(path: Path) -> Image.Image:
    with Image.open(path) as raw:
        return ImageOps.exif_transpose(raw).convert("L")


def _iter_images(path: Path) -> Iterator[Image.Image]:
    """按文件类型逐页产出灰度图。"""
    if path.suffix.lower() in PDF_SUFFIXES:
        yield from _pdf_pages(path)
    else:
        yield _load(path)


def _read_codes(image: Image.Image) -> list[bytes]:
    import zxingcpp

    found = []
    for barcode in zxingcpp.read_barcodes(image):
        payload = bytes(barcode.bytes)
        if payload:
            found.append(payload)
    return found


def _tiles(image: Image.Image, overlap: float = 0.38) -> list[Image.Image]:
    width, height = image.size
    spans = ((0, 0.62), (overlap, 1)) if width >= 400 else ((0, 1),)
    views = [image]
    for x1, x2 in spans:
        for y1, y2 in spans:
            box = (round(x1 * width), round(y1 * height), round(x2 * width), round(y2 * height))
            if box[2] - box[0] > 40 and box[3] - box[1] > 40:
                views.append(image.crop(box))
    return views


def collect(paths: list[Path], tiled: bool = True) -> tuple[list[bytes], list[str]]:
    """从一组图像 / PDF 读出所有码块。返回 (packets, 报告行)。

    跨文件全局去重：同一码块常会在相邻两面的照片里各出现一次（取景重叠），
    若按文件累加会把重复计数混进"读回数量"，让人误以为超过 n。

    只统计**通过 PBV1 头部校验**的码块：页面上的说明文字常被 zxing 误当作小码读出
    （实测有 `85-2`、`87-10` 这类 4–5 字节的假命中），混进计数会让人看不懂。
    """
    import pbv1

    seen: dict[bytes, int] = {}
    report: list[str] = []
    junk: set[bytes] = set()
    for path in paths:
        try:
            pages = list(_iter_images(path))
        except (OSError, RuntimeError) as error:
            report.append(f"{path.name}: 无法打开（{error}）")
            continue
        codes: set[bytes] = set()
        for page in pages:
            views = _tiles(page) if tiled else [page]
            for view in views:
                for payload in _read_codes(view):
                    if pbv1.parse_packet(payload) is None:
                        junk.add(payload)
                        continue
                    codes.add(payload)
        for payload in codes:
            seen[payload] = seen.get(payload, 0) + 1
        unit = f"{len(pages)} 页" if len(pages) > 1 else ""
        prefix = f"{path.name} {unit}".strip()
        report.append(f"{prefix}: 读出 {len(codes)} 个有效码块")
    # 只有当某个码块在**多于一张图**中出现时才算跨图重复；
    # 同一张图内的分区裁切造成重复读出是正常现象，不应计入。
    duplicates = sum(1 for count in seen.values() if count > 1)
    if duplicates:
        report.append(f"跨图重复的码块 {duplicates} 个（已去重）")
    if junk:
        report.append(f"非备份码的误识别 {len(junk)} 个（已忽略）")
    return list(seen), report


def gather(directory: Path) -> list[Path]:
    """收集目录下可直接读取的文件（图像与 PDF）。"""
    files = sorted(
        p
        for p in directory.iterdir()
        if p.suffix.lower() in IMAGE_SUFFIXES or p.suffix.lower() in PDF_SUFFIXES
    )
    if not files:
        raise FileNotFoundError(f"{directory} 下没有图像或 PDF 文件")
    return files

