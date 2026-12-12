# Changelog

格式参照 [Keep a Changelog](https://keepachangelog.com/)；版本遵循语义化。

## [Unreleased]

### Changed（变更）

- **README 改为英文主版**，原中文版完整保留为 [`README.zh-CN.md`](README.zh-CN.md)，两者顶部互加语言切换。
  动机：仓库面向国际受众，中文正文会让英语读者在首屏离开，也拉低搜索匹配。

### Fixed（修复）

- **主语言被误报为 JavaScript**。`tools/jsQR.js` 是一份 251 KB 的第三方副本，体量盖过全部
  Python 实现（约 35 KB），使 GitHub 把本仓库的语言标成 JavaScript，按 Python 检索时被过滤。
  已把它移到 [`vendor/`](vendor/)（linguist 按目录名识别第三方代码），并在 `.gitattributes`
  里保留显式规则兜底；两处 HTML 的 `<script src>` 与文档引用同步更新。

## [1.0.0] - 2026-12-10

首个公开版本。

### Added（新增）

- **PBV1 格式规范**（`docs/SPEC.md`）：自描述码块、GF(256) Cauchy 型纠删、bz2 压缩、
  QR V40-L 码图、可配置版面。规范足以支撑第三方独立实现。
- **核心编解码**（`pbv1.py`）：仅用 Python 标准库 + bz2，约 200 行。
  - 每个码块携带 `magic/index/k/n/length/sha256`，单码即可推断全部参数。
  - 任意 `k` 个有效码块可恢复；缺任意 `m` 块仍完整。
  - CRC-32 过滤页面文字误识别；SHA-256 校验最终还原结果。
- **版面渲染**（`layout.py`）：16 开 / A4 / A5 / B5，600dpi，可打印 PDF，
  支持内外侧边距与首面奇偶。
- **扫描端**（`scan.py`）：从照片读回，分区裁切提升小码识别率，跨图去重。
- **命令行**（`pbv1_cli.py`）：`encode` / `decode` / `selftest`。
- **测试**（`tests/test_roundtrip.py`）：7 项，覆盖往返、丢块、篡改拒绝、混合备份拒绝、
  自描述、小模块。
- **实测数据**（`docs/MEASUREMENTS.md`）：738KB 公版名著 → 6 页，读回 100%；
  实体打印 0.212mm 模块 80/80 读回。

### Known limitations（已知局限）

- 装订成书后的实拍回扫**尚未验证**；目前验证止于 600dpi 数字回扫与单张样码近拍。
- 不提供加密与签名，需由使用者在编码前自行处理。
- 单码块净数据上限受 QR V40-L（2953 B）约束，默认取 2800 B。

### Provenance（来源）

由 `open-research-lab` 从既有纸基光学备份研究中抽取、脱敏并重构。
原始研究中的书稿内容未进入本仓库；示例改用公有领域作品。
