# 可发现性整改记录 — paper-optical-backup

时间：2026-12-12
触发：以「路人视角」做英语可发现性实测，14 条查询仅 1 条命中（且依赖自造词）。

## 整改前实测（基线）

| 项 | 状态 |
|---|---|
| README 语言 | 中文（中文占 33.3%） |
| 仓库 description | 英文，但以自造词 `PBV1` 开头 |
| topics | **空** |
| homepage | **空**（尽管 `paper.corvinyu.com` 实际存活） |
| stars / forks | 0 / 0 |
| 主语言 | **JavaScript**（被 251 KB 的 `tools/jsQR.js` 拉偏，Python 仅 35 KB） |
| Release | 无 |
| 站内搜索 | `paper backup qr` 第 19；`qr code backup` / `print file as qr codes` 未进 top20 |

## 已执行的整改

### 1. README 英文化为主版
- `README.md` 全英文（仅保留语言切换那一行的 4 个中文字符）
- 原中文版完整保留为 `README.zh-CN.md`，两份顶部互加语言切换
- 首段直接铺开检索词：paper backup / QR codes / print / book / phone camera
- commit `47f2fdd`

### 2. 修正主语言误报
- `tools/jsQR.js` → `vendor/jsQR.js`（linguist 按目录名排除，规则见其
  `vendor.yml` 的 `(^|/)vendors?/`）
- `.gitattributes` 追加 `vendor/* linguist-vendored linguist-generated` 作兜底
- `tools/verify.html`、`tools/scan.html` 的 `<script src>` 同步改为 `../vendor/jsQR.js`
- commit `309e16a`
- ⚠️ **截至本次记录，`/languages` API 仍返回旧值**（`JavaScript: 300667`，与移动前完全一致）。
  这是 GitHub 统计的异步缓存，配置本身已正确，需等后台重算。

  > ⚠️ **2026-12-12 22:30 更新：上述"等后台重算"的预期已作废。** 移动后数小时内多次核验，
  > 数值**一字未变**，说明根本没有重算队列在跑。新推断：linguist 统计由 **git push 事件**驱动，
  > 而本项目所有提交都经 Git Data API 改 ref，绕过了该事件；本机 `git push` 实测卡死，
  > 无法用真 push 验证此推断。若数日后仍为 JavaScript，替代方案是让 `tools/*.html`
  > 从 CDN 引 jsQR，接受离线可用性下降。详见 `.handoff/2026-12-12-2235-discoverability-fixes.md`。

### 3. 仓库元数据
```
description : Paper backup of any file as printable QR codes. Print the pages into the back of a
              book; recover the original byte-exact later from phone photos. 738 KB book = 6 pages.
              PBV1 format, MIT.
homepage    : https://paper.corvinyu.com/
topics      : archival, backup, barcode, cold-backup, data-preservation, digital-preservation,
              long-term-storage, offline-storage, paper-backup, python, qr, qr-code
release     : v1.0.0
```

### 4. 新增 prior-art 章节
列出 7 个同类项目并逐条说明差异。既是真实有用的对比，也让「竞品名相关」的长尾查询
有机会命中。所有外链**逐个验证过**——原 `www.ollydb.com/paperback/` 已 404（域名停放），
改为指向仍在维护的 `paperback.rs`，并在文中说明旧官网已失效。
commit `6117131`

### 5. 新增可复用推送工具
`tools/gh_api_push_head.py`：本机 `git push` 会无限期卡死（实测 `--dry-run` 120 秒无输出），
该脚本从提交 diff 自动推导文件清单，经 Git Data API 推送，支持 rename 的旧路径删除。
区别于原有的 `tools/gh_api_push.py`（硬编码 FILES 列表的一次性脚本）。

### 6. README 徽章 + 真实 CI
`README.md` / `README.zh-CN.md` 顶部各 7 个徽章：

```
license MIT · python 3.10+ · tests(passing) · format PBV1 · QR V40-L · no network needed · status stable
```

**测试徽章接的是真实 CI，不是手写数字**。新增 `.github/workflows/tests.yml`：
pytest 在 Python 3.10 与 3.12 上各跑一遍，另加一个 CLI selftest job。

推送后实跑结果（run `48984771837`）：`test (3.10)` / `test (3.12)` / `selftest` **3 个 job 全 success**，
徽章实际渲染为 `tests - passing`。

踩到的坑（已修，写下来免得重犯）：
- PowerShell 里用 `git commit -m "多行且含双引号"` 会把引号吞掉，`commit` 直接报 `pathspec`
  错误、**而推送脚本随后仍然推了旧 HEAD**，于是 CI 文件没上去、徽章变成死链。
  改为把消息写进文件 + `git commit -F`。
- 推完必须回头核验远端实际内容（`gh api .../contents/<path>`），不能只看脚本打印的
  "pushed to main"。

## 整改后复测

| 查询 | 名次 |
|---|---|
| `printable qr codes backup book` | **1** |
| `qr code book backup` | **1** |
| `paper optical backup` | 1 |
| `paper backup python` | 8 |
| `print file as qr codes` | 16 |
| `paper backup qr` | 19 |
| `qr code backup` | 未进 top20 |

topic 页面收录：`paper-backup`、`qr-code`、`offline-storage` 均已包含。

## 经验与遗留

### 经验
1. **新仓库最缺的不是功能而是信号**：0 star / 0 外部引用时，纯文本匹配几乎打不过已积累
   交互信号的老项目。topics + description + 英文正文是低成本、可立即见效的部分。
2. **自造词是搜索黑洞**：`PBV1`、`paper optical backup` 在外部世界搜索量为零，只适合作为
   格式名出现在正文，不能占据标题与 description 首位。
3. **`git push` 在本机不可用**，任何发布都必须走 GitHub API 通道。
4. **外链必须逐个验证**：官网会消失（ollydb.com 已停放），挂死链比不挂更伤。

### 遗留（尚未解决）
- [ ] `/languages` 仍报 JavaScript，等 GitHub 后台异步重算；若数日后仍不变，
      需考虑把 `vendor/jsQR.js` 改走 CDN 引用（会牺牲离线可用性，需权衡）
- [ ] stars 仍为 0。**外部引用是唯一突破口**：Show HN / r/DataHoarder / r/Backup /
      r/selfhosted / Awesome 列表 PR。这些属于对外发布动作，需用户决定是否执行
- [ ] `docs/` 下中文文档（SPEC/MEASUREMENTS/SYMBOLOGIES）未英文化，英语读者点进细节页仍会遇阻
