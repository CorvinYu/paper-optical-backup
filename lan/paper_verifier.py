"""Read printed archive blocks, check CRC and recover an exact UTF-8 file."""
import argparse
import bz2
import hashlib
import struct
import sys
import zlib
from collections import defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'lib'))
HEADER = struct.Struct('>4sBBBI32s')
MAGIC = b'PBV1'
BOOK_MAGIC = b'PBMD1'
EXP = [0] * 512
LOG = [0] * 256
value = 1
for i in range(255):
    EXP[i], LOG[value] = value, i
    value <<= 1
    if value & 256:
        value ^= 0x11d
for i in range(255, 512):
    EXP[i] = EXP[i-255]
TABLE = tuple(bytes(0 if not a or not b else EXP[LOG[a]+LOG[b]] for b in range(256)) for a in range(256))


def matrix_row(index, k):
    if index < k:
        return [int(index == j) for j in range(k)]
    return [EXP[255-LOG[index ^ j]] for j in range(k)]


def combine(rows, coeffs):
    size = len(rows[0])
    value = 0
    for row, coefficient in zip(rows, coeffs):
        if coefficient:
            value ^= int.from_bytes(row.translate(TABLE[coefficient]), 'big')
    return value.to_bytes(size, 'big')


def encode(source, k, n, block_size):
    if not (1 <= k <= n <= 255 and (k-1)*block_size < len(source) <= k*block_size):
        raise ValueError('无效的分块尺寸')
    data = source.ljust(k*block_size, b'\0')
    rows = [data[i:i+block_size] for i in range(0, len(data), block_size)]
    digest = hashlib.sha256(source).digest()
    for i in range(n):
        part = rows[i] if i < k else combine(rows, matrix_row(i,k))
        packet = HEADER.pack(MAGIC, i, k, n, len(source), digest) + part
        yield packet + struct.pack('>I',zlib.crc32(packet))


def read_block(packet):
    if len(packet) <= HEADER.size+4 or packet[:4] != MAGIC:
        return None
    if zlib.crc32(packet[:-4]) != int.from_bytes(packet[-4:],'big'):
        return None
    _, i, k, n, length, digest = HEADER.unpack_from(packet)
    part = packet[HEADER.size:-4]
    if not (i < n and 1 <= k <= n and (k-1)*len(part) < length <= k*len(part)):
        return None
    return (digest,k,n,length,len(part)),i,part


def recover(key, parts):
    digest,k,_,length,size = key
    if len(parts) < k:
        raise ValueError(f'至少还需 {k-len(parts)} 个不同的有效块')
    indices = sorted(parts)[:k]
    matrix = [matrix_row(i,k) for i in indices]
    data = [int.from_bytes(parts[i], 'big') for i in indices]
    for column in range(k):
        pivot = next(i for i in range(column,k) if matrix[i][column])
        matrix[column],matrix[pivot] = matrix[pivot],matrix[column]
        data[column],data[pivot] = data[pivot],data[column]
        inverse = EXP[255-LOG[matrix[column][column]]]
        matrix[column] = [TABLE[inverse][a] for a in matrix[column]]
        data[column] = int.from_bytes(data[column].to_bytes(size,'big').translate(TABLE[inverse]),'big')
        for row in range(k):
            if row == column or not matrix[row][column]:
                continue
            factor = TABLE[matrix[row][column]]
            matrix[row] = [a ^ factor[b] for a,b in zip(matrix[row],matrix[column])]
            data[row] ^= int.from_bytes(data[column].to_bytes(size,'big').translate(factor),'big')
    result = b''.join(row.to_bytes(size,'big') for row in data)[:length]
    if hashlib.sha256(result).digest() != digest:
        raise ValueError('恢复文件的 SHA-256 校验失败')
    return result


def restore_file(result):
    if not result.startswith(BOOK_MAGIC):
        return result, '.txt'
    start = len(BOOK_MAGIC)
    digest = result[start:start+32]
    stream = bz2.BZ2Decompressor()
    try:
        source = stream.decompress(result[start+32:], max_length=16*1024*1024)
    except (OSError, EOFError) as error:
        raise ValueError('书稿压缩数据无效') from error
    if not stream.eof or stream.unused_data or hashlib.sha256(source).digest()!=digest:
        raise ValueError('还原后 Markdown 的 SHA-256 校验失败')
    return source, '.md'


def inspect(paths, ignore=0, output=None, tiled=False):
    from PIL import Image, ImageOps
    import zxingcpp

    groups = defaultdict(dict)
    ignored_formats = defaultdict(set)
    messages = []
    for path in paths:
        try:
            with Image.open(path) as raw:
                image = ImageOps.exif_transpose(raw).convert('L')
        except OSError as error:
            messages.append(f'{path.name}  无法打开图像（{error}）')
            continue
        views = [image]
        if tiled:
            w,h = image.size
            for x1,x2 in ((0,.62),(.38,1)):
                for y1,y2 in ((0,.62),(.38,1)):
                    views.append(image.crop((round(x1*w), round(y1*h), round(x2*w), round(y2*h))))
        codes = {}
        for view in views:
            for barcode in zxingcpp.read_barcodes(view):
                codes[barcode.bytes] = barcode.format.name
        valid = 0
        for packet, kind in codes.items():
            block = read_block(packet)
            if block:
                key,index,part = block
                groups[key][index] = part
                valid += 1
            else:
                ignored_formats[kind].add(packet)
        messages.append(f'{path.name}  识别 {len(codes)} 个码，备份块 {valid} 个')
    for kind, packets in sorted(ignored_formats.items()):
        sizes = ', '.join(str(len(packet)) for packet in sorted(packets,key=len))
        messages.append(f'普通 {kind} 码 {len(packets)} 个（字节数 {sizes}）')
        for packet in sorted(packets):
            if packet.startswith((b'https://',b'http://')):
                messages.append('  '+packet.decode('utf-8',errors='replace'))
    success = False
    for key,parts in sorted(groups.items()):
        digest,k,n,_,_ = key
        selected = {i:parts[i] for i in sorted(parts)[ignore:]}
        missing = ', '.join(f'{i+1:02d}' for i in range(n) if i not in selected)
        messages.append(f'\n备份 {digest.hex()[:12]}  已读 {len(parts)}/{n}，参与恢复 {len(selected)}，需要 {k}')
        messages.append(f'缺块或模拟擦除 {missing or "无"}')
        try:
            result,extension = restore_file(recover(key,selected))
        except ValueError as error:
            messages.append(str(error))
            continue
        success = True
        messages.append(f'恢复成功  {len(result):,} 字节\nSHA-256 {hashlib.sha256(result).hexdigest()}')
        if output:
            output.mkdir(parents=True,exist_ok=True)
            path = output / f'恢复-{digest.hex()[:12]}{extension}'
            path.write_bytes(result)
            messages.append(str(path))
    return '\n'.join(messages), success


def gui():
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    window = tk.Tk()
    window.title('纸本光学备份验证器')
    window.geometry('850x510')
    panel = ttk.Frame(window,padding=14)
    panel.pack(fill='both',expand=True)
    ttk.Label(panel,text='读取 QR、Data Matrix 和 Aztec 图像，汇总校验通过的备份块。').pack(anchor='w')
    settings = ttk.Frame(panel)
    settings.pack(fill='x',pady=10)
    ttk.Label(settings,text='模拟丢弃块数').pack(side='left')
    discard = tk.IntVar(value=1)
    ttk.Spinbox(settings,from_=0,to=255,textvariable=discard,width=5).pack(side='left',padx=6)
    tiled = tk.BooleanVar(value=True)
    ttk.Checkbutton(settings,text='额外分区搜码',variable=tiled).pack(side='left',padx=12)
    report = tk.Text(panel,wrap='word')
    report.pack(side='bottom',fill='both',expand=True,pady=(10,0))

    def run(paths):
        if not paths:
            return
        report.delete('1.0','end')
        report.insert('end','正在读取图像…\n')
        window.update_idletasks()
        try:
            if discard.get() < 0:
                raise ValueError('丢弃块数须为非负整数')
            result,_ = inspect(paths,discard.get(),ROOT/'恢复结果',tiled.get())
            report.insert('end',result)
        except (ImportError,OSError,ValueError,tk.TclError) as error:
            messagebox.showerror('验证器',str(error))

    def choose():
        names = filedialog.askopenfilenames(filetypes=[('图像','*.jpg *.jpeg *.png *.bmp *.tif *.tiff'),('所有文件','*')])
        run([Path(name) for name in names])

    ttk.Button(settings,text='打开照片',command=choose).pack(side='left',padx=6)
    ttk.Button(settings,text='运行内置缺损样张',command=lambda:run(sorted((ROOT/'demo').glob('*.png')))).pack(side='left',padx=6)
    window.mainloop()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('images',nargs='*',type=Path)
    parser.add_argument('--ignore',type=int,default=0)
    parser.add_argument('--output',type=Path)
    parser.add_argument('--tiles',action='store_true')
    args = parser.parse_args()
    if args.ignore < 0:
        parser.error('--ignore must be nonnegative')
    if args.images:
        result,success = inspect(args.images,args.ignore,args.output,args.tiles)
        print(result)
        sys.exit(0 if success else 2)
    else:
        gui()
