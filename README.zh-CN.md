# paper-optical-backup

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab.svg)](https://www.python.org/downloads/)
[![tests](https://github.com/CorvinYu/paper-optical-backup/actions/workflows/tests.yml/badge.svg)](https://github.com/CorvinYu/paper-optical-backup/actions/workflows/tests.yml)
[![format: PBV1](https://img.shields.io/badge/format-PBV1-informational.svg)](docs/SPEC.zh-CN.md)
[![QR V40-L](https://img.shields.io/badge/QR-V40--L-black.svg)](docs/SYMBOLOGIES.md)
[![offline](https://img.shields.io/badge/no%20network%20needed-yes-success.svg)](README.md)
[![status: stable](https://img.shields.io/badge/status-stable-brightgreen.svg)](CHANGELOG.md)

[English](README.md) | 简体中文

把任意文件编码成**纯黑白二维码**，印在书末几页，日后用手机拍照即可**逐字节**恢复原文件。

一本 738KB 的长篇小说，全文备份只需 **6 页** A4/16 开纸。

![一个码块的近景](docs/images/qr-module-closeup.png)

*每个码块就是一个标准 QR V40-L：177×177 模块，承载 2,847 字节。*
*纯黑白、只用标准 QR —— 任何扫码库都能读，不需要专用软件。*

![六页总览](docs/images/six-pages-overview.png)

*《Pride and Prejudice》全文（738,046 字节）→ 6 页，每页 15 个码块，共 88 块。*
*页眉印着码块区间与载荷 SHA-256，恢复后可直接比对。*

```bash
python pbv1_cli.py encode book.txt --module 0.212 -o build/   # 生成可打印 PDF
python pbv1_cli.py decode photos/  --expect book.txt          # 从照片恢复并校验
```

> **想亲眼看它工作？**
> - **在线扫真纸**：手机打开 <https://paper.corvinyu.com/>，对着打印出来的码页直接扫，
>   凑够门槛后下载恢复的文件（服务端 zxing 解码，见 [lan/](lan/)）。
> - **浏览器里跑一遍**：打开 [`tools/verify.html`](tools/verify.html)，用 jsQR 解码仓库里的
>   示例页图，现场跑完 CRC、纠删与 SHA-256 校验。

## 它解决什么问题

纸质书会丢、会霉、会被扔掉；电子文件会随硬盘损坏、网盘关停、账号注销而消失。
把内容编码成纸上可拍照的码，等于给数字文件加一份**不依赖任何设备、不依赖任何公司**的副本：
只要有纸、有光、有手机摄像头，几十年后仍能读回来。

它特别适合这些场景：

- 想把某份**重要文本**跟纸书一起长期保存（家谱、笔记、论文、遗嘱、密钥恢复分片）；
- 想给打印稿加一份"内含全文"的自恢复备份；
- 断网/断电/设备全毁的情况下，仍需要一个**离线可读**的兜底副本。

## 为什么不直接用现成方案

已经有一些纸本备份项目（PaperBack、Paperkey、Twibright 等），本项目与它们的差异：

| | PBV1 |
|---|---|
| 码制 | **标准 QR**（任何扫码 App / 库都能读，不自研码制） |
| 自描述 | **每个码块自带** k、n、长度、SHA-256，不需要额外说明书 |
| 丢页容错 | 外层 Cauchy 型 MDS 纠删，**丢任意 m 块仍可恢复** |
| 依赖 | Python 标准库 + Pillow/segno/zxingcpp，无云服务 |
| 可审计 | 核心编解码约 200 行，协议见 [docs/SPEC.md](docs/SPEC.md) |

设计上刻意**不做**自定义码制、不做彩色、不做加密——这些都会牺牲"任何人拿现成工具就能读回"的能力。

### 同类项目与已有实现

如果你在挑纸备份工具，这些值得一并了解：

- **PaperBack**（Oleh Yuschuk）—— 经典 Windows 原版；其旧官网已失效，今天想用这个格式可走
  [paperback.rs](https://github.com/J0s3f/paperback.rs)，一个读写同一页面格式的 Rust 命令行移植。
  高密度点阵格式，必须配套解码器。
- [paperbackup](https://github.com/intra2net/paperbackup) —— 输出条码 PDF，面向 ASCII 装甲的
  GPG/SSH 密钥，只适合小载荷。
- [qr-backup](https://github.com/za3k/qr-backup) —— Python，可打印 QR 码页，摄像头回读。
  通用场景下最接近的替代品，默认 3 KB/页。
- [paperify](https://github.com/alisinabh/paperify) —— 极简 QR 纸备份，shell + qrencode。
- [Papiro](https://github.com/dtonon/papiro) —— 文件或目录转 QR 码页。
- [qrpack](https://pypi.org/project/qrpack/) —— 目录打包成可打印 QR 页，带 SHA-256 校验。
- [hardback](https://pypi.org/project/hardback/0.10.0/) —— 把文档排成一本内容由 QR 块组成的
  EPUB 书。概念上与本项目最接近，但 2019 年后未再维护。

与以上所有项目相比，本项目的差异点是 **标准 QR 码制**、**每个码块自描述**、
以及**能整面丢失的 MDS 纠删**——代价是每页字节密度低于自定义光学格式。

## 快速开始

```bash
pip install pillow segno zxingcpp

# 生成码页（默认 16 开、0.212mm 模块、600dpi）
python pbv1_cli.py encode myfile.txt -o build/

# 打印 build/datapages.pdf，务必选「实际大小 / 100%」

# 手机逐码拍照后，把照片放进一个目录
python pbv1_cli.py decode photos/ --expect myfile.txt
```

不带自己的数据也能验证整条链路：

```bash
python pbv1_cli.py selftest --size 200000 --binary
```

## 实测数据

| 样本 | 源大小 | 压缩后 | 码块 | 页数 |
|---|---:|---:|---:|---:|
| 《Pride and Prejudice》（公版） | 738,046 B | 186,321 B | 88（k=67, m=21） | **6** |
| 低重复中文文本 | 665,010 B | 74,137 B | 48 | 4 |
| 随机二进制 | 200,000 B | 201,291 B | 93 | 7 |

- 全部**读回 100%**，逐字节一致，并验证过「丢掉整整一页仍可恢复」。
- 实体打印（0.212mm 模块，600dpi）实测 **80/80 码全部读回**，缺任意一面均可恢复。
- **未验证**：装订成书后的实拍回扫。详见 [docs/MEASUREMENTS.md](docs/MEASUREMENTS.md)。

## 参数速查

| 参数 | 默认 | 说明 |
|---|---|---|
| `--module` | 0.212 | 模块尺寸（mm）。越小越省纸，但打印/拍摄要求越高 |
| `--paper` | 16k | `16k` / `a4` / `a5` / `b5` |
| `--parity` | 21 | 校验块数，即可承受的整块丢失数 |
| `--block-size` | 2800 | 每码块净数据字节数（上限受 QR V40-L 2953 B 约束） |
| `--dpi` | 600 | 打印分辨率 |

## 目录

| 路径 | 内容 |
|---|---|
| `pbv1.py` | 核心编解码（协议头、GF(256) 纠删、压缩） |
| `layout.py` | 版面与可打印 PDF 渲染 |
| `scan.py` | 从照片读回码块 |
| `pbv1_cli.py` | 命令行入口 |
| `lan/` | **手机扫码服务**：浏览器抓帧 → 服务端 zxing 解码 → 下载恢复文件 |
| `docs/SPEC.md` | **格式规范**（可据此独立实现）· [中文](docs/SPEC.zh-CN.md) |
| `docs/MEASUREMENTS.md` | 实测数据与复现方式 |
| `docs/SYMBOLOGIES.md` | **码制对比**：QR / Data Matrix / Aztec 实测 |
| `tests/` | 自动化验证 |
| `vendor/` | 第三方代码（jsQR 1.4.0，Apache-2.0），本地副本以便离线使用 |
| `examples/` | 示例样本与产物 |

## 局限与诚实说明

- **不加密**。码图肉眼可见，需要保密请先自行加密再编码。
- **不防伪**。SHA-256 只保证完整性，不防篡改。
- **恢复不保证**。纸张、墨水、打印机、拍摄条件都会影响结果。纸质备份只能作为
  **冗余之一**，重要数据请同时保留多份数字副本。
- 装订后的实拍表现尚未验证，请按目标纸张**先试印一面**再决定批量。

## 许可

[MIT](LICENSE)。示例用的《Pride and Prejudice》为公有领域作品（Project Gutenberg 电子版）。

## 来源

本项目是从一项纸基光学备份研究中抽取、脱敏并重构而来的可复用实现。
原始研究保留了完整的设计权衡与实体实验记录。
