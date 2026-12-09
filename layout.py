"""PBV1 版面渲染：把码块排成可直接打印的页面 / PDF。

版面规则（与 docs/SPEC.md §4 对应）：

- 以「模块」为最小单位。module_mm 是**标称**尺寸，落地时取整到整数像素，
  effective_mm 才是实际印出来多大；输出必须记录 effective_mm。
- 每个码四周留 4 模块静区（QR 规范要求），静区计入占用尺寸。
- 页边距内外侧不同（装订侧留宽），可指定首面为奇数页或偶数页。
- 纸张尺寸可配置，默认 185×260mm（16 开）。

依赖 Pillow 与 segno；segno 只负责生成 QR 模块矩阵。
"""

from __future__ import annotations

from io import BytesIO
from math import ceil
from pathlib import Path
import os

from PIL import Image, ImageDraw, ImageFont
import segno

MM_PER_INCH = 25.4
DEFAULT_DPI = 600
QUIET_MODULES = 4
QR_VERSION = 40
QR_MODULES = 17 + 4 * QR_VERSION  # V40 = 177 模块

# 名义纸型，单位毫米
PAPER = {
    "16k": (185.0, 260.0),
    "a4": (210.0, 297.0),
    "a5": (148.0, 210.0),
    "b5": (176.0, 250.0),
}


def px(mm: float, dpi: int = DEFAULT_DPI) -> int:
    return round(mm * dpi / MM_PER_INCH)


def module_pixels(module_mm: float, dpi: int = DEFAULT_DPI) -> int:
    """每模块的整数像素数。低于 2 不可用（打印机会糊成一片）。"""
    value = max(2, round(module_mm / MM_PER_INCH * dpi))
    if value < 2:
        raise ValueError(f"模块过小：{module_mm}mm 在 {dpi}dpi 下不足 2 像素")
    return value


def geometry(
    module_mm: float,
    paper: tuple[float, float],
    dpi: int = DEFAULT_DPI,
    margin_mm: float = 14.0,
    gap_mm: float = 3.0,
    header_mm: float = 18.0,
) -> dict:
    """计算每页能放几个码。全部以整数像素为准，避免 mm 与像素取整不一致导致重叠。"""
    step = module_pixels(module_mm, dpi)
    slot = (QR_MODULES + 2 * QUIET_MODULES) * step
    gap = px(gap_mm, dpi)
    margin = px(margin_mm, dpi)
    header = px(header_mm, dpi)
    width, height = px(paper[0], dpi), px(paper[1], dpi)
    inner_w, inner_h = width - 2 * margin, height - 2 * margin - header
    if slot > inner_w or slot > inner_h:
        raise ValueError(
            f"模块 {module_mm}mm 太大：单个码占用 {slot / dpi * MM_PER_INCH:.1f}mm，超出可用版面"
        )
    columns = max(1, (inner_w + gap) // (slot + gap))
    rows = max(1, (inner_h + gap) // (slot + gap))
    return {
        "dpi": dpi,
        "module_px": step,
        "effective_mm": round(step * MM_PER_INCH / dpi, 4),
        "slot_px": slot,
        "gap_px": gap,
        "margin_px": margin,
        "header_px": header,
        "page_px": (width, height),
        "columns": columns,
        "rows": rows,
        "per_page": columns * rows,
    }


def qr_matrix(packet: bytes) -> bytes:
    """V40-L 字节模式。载荷是任意二进制，必须走 byte 模式。"""
    code = segno.make(packet, version=QR_VERSION, error="l", mode="byte", boost_error=False)
    return b"".join(bytes(row) for row in code.matrix)


def _font(size: int, bold: bool = False):
    candidates = [
        Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / ("msyh.ttc" if not bold else "msyhbd.ttc"),
        Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "simhei.ttf",
        Path("/System/Library/Fonts/PingFang.ttc"),
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    ]
    for path in candidates:
        if path.is_file():
            try:
                return ImageFont.truetype(str(path), size)
            except OSError:
                continue
    return ImageFont.load_default(size=size)


def _render_code(matrix: bytes, step: int, quiet: int) -> Image.Image:
    """把一个 QR 模块矩阵放大成 1 位黑白图，四周带静区。"""
    qr = Image.frombytes("L", (QR_MODULES, QR_MODULES), matrix.translate(bytes.maketrans(b"\x00\x01", b"\xff\x00")))
    qr = qr.convert("1", dither=Image.Dither.NONE).resize((QR_MODULES * step, QR_MODULES * step), Image.Resampling.NEAREST)
    slot = Image.new("1", (QR_MODULES * step + 2 * quiet, QR_MODULES * step + 2 * quiet), 1)
    slot.paste(qr, (quiet, quiet))
    return slot


def render_pages(
    packets: list[bytes],
    info: dict,
    module_mm: float = 0.212,
    paper: str = "16k",
    dpi: int = DEFAULT_DPI,
    margin_mm: float = 14.0,
    inside_mm: float | None = None,
    outside_mm: float | None = None,
    gap_mm: float = 3.0,
    start: str = "verso",
    title: str = "Paper backup",
    label: bool = True,
) -> dict:
    """渲染成若干页 PNG（内存中），返回页图与几何信息。

    inside_mm / outside_mm 用于左右页区分装订侧；缺省时两侧都用 margin_mm。
    """
    size = PAPER.get(paper)
    if size is None:
        raise ValueError(f"未知纸型 {paper}，可选：{', '.join(PAPER)}")
    if inside_mm is None:
        inside_mm = margin_mm
    if outside_mm is None:
        outside_mm = margin_mm

    base = geometry(module_mm, size, dpi=dpi, margin_mm=max(inside_mm, outside_mm), gap_mm=gap_mm)
    step, quiet = base["module_px"], QUIET_MODULES * base["module_px"]
    slot = base["slot_px"]
    per_page = base["per_page"]
    page_count = ceil(len(packets) / per_page)

    matrices = [qr_matrix(p) for p in packets]
    shades = [_render_code(m, step, quiet) for m in matrices]

    pages = []
    for page in range(page_count):
        recto = (page % 2 == 0) == (start == "recto")
        left = px(inside_mm if recto else outside_mm, dpi)
        right = px(outside_mm if recto else inside_mm, dpi)
        top = px(19.5, dpi)
        bottom = px(20.0, dpi)
        width, height = base["page_px"]
        image = Image.new("1", (width, height), 1)
        draw = ImageDraw.Draw(image)

        usable_w = width - left - right - slot
        usable_h = height - top - bottom - slot
        step_x = usable_w / (base["columns"] - 1) if base["columns"] > 1 else 0
        step_y = usable_h / (base["rows"] - 1) if base["rows"] > 1 else 0

        first = page * per_page
        last = min(first + per_page, len(packets))
        for offset in range(last - first):
            row, column = divmod(offset, base["columns"])
            x = left + round(column * step_x)
            y = top + round(row * step_y)
            image.paste(shades[first + offset], (x, y))

        if label:
            blocks = f"Codes {first + 1}-{last} of {len(packets)} · recovery needs {info['k']} distinct codes"
            head = f"{title} · page {page + 1}/{page_count}"
            digest = f"payload SHA-256 {info['sha256']}"
            draw.text((left, px(5.5, dpi)), head, font=_font(px(3.2, dpi), True), fill=0, anchor="lt")
            draw.text((left, px(10.0, dpi)), blocks, font=_font(px(2.6, dpi)), fill=0, anchor="lt")
            draw.text((left, px(14.2, dpi)), digest, font=_font(px(2.6, dpi)), fill=0, anchor="lt")
            draw.text(
                (left, height - px(14.0, dpi)),
                "Scan with the offline decoder to recover the original file.",
                font=_font(px(2.6, dpi)),
                fill=0,
                anchor="lt",
            )
        pages.append(image)

    return {
        "pages": pages,
        "page_count": page_count,
        "per_page": per_page,
        "geometry": base,
        "paper": paper,
        "paper_mm": size,
        "info": info,
    }


def save_pdf(rendered: dict, path: Path, dpi: int = DEFAULT_DPI) -> Path:
    """输出可直接打印的 PDF。打印时必须选「实际大小 / 100%」，否则码点被缩放。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    pages = rendered["pages"]
    for page in pages:
        page.info["dpi"] = (dpi, dpi)
    pages[0].save(path, "PDF", resolution=dpi, save_all=True, append_images=pages[1:])
    return path


def save_pngs(rendered: dict, directory: Path, dpi: int = DEFAULT_DPI) -> list[Path]:
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    written = []
    for index, page in enumerate(rendered["pages"], 1):
        target = directory / f"datapage-{index:02d}.png"
        page.save(target, dpi=(dpi, dpi))
        written.append(target)
    return written


def png_bytes(page: Image.Image, dpi: int = DEFAULT_DPI) -> bytes:
    buffer = BytesIO()
    page.save(buffer, format="PNG", dpi=(dpi, dpi))
    return buffer.getvalue()
