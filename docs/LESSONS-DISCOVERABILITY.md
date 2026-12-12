# 新开源仓库的可发现性：实测经验

> 来自 2026-12-12 对 `paper-optical-backup` 的一轮「路人视角」实测与整改。
> 基线：14 条英语查询命中 1/14。整改后多条查询进入 top20 或第 1 名。
> 本文只写**能迁移到其他项目**的结论，具体数据见
> [`DISCOVERABILITY-AUDIT-20261212.md`](DISCOVERABILITY-AUDIT-20261212.md)。

---

## 一、核心判断：新仓库缺的不是功能，是信号

零 star、零 fork、零外部引用时，**纯文本匹配几乎打不过已有交互信号的老项目**。
搜索引擎排序里，star / fork / issue 活动 / 外部链接的权重远高于 README 正文关键词。

对标数据（同一查询 `paper backup qr`）：

| 项目 | star | 排名 |
|---|---:|---:|
| `za3k/qr-backup` | 191 | 2 |
| 本项目（整改前） | 0 | 19 |

**含义**：不要指望靠改 README 冲进前三。README 能做的只是「把已有的信号接上」，
真正的位置要靠外部引用。

---

## 二、能立刻见效的五件事（按投入产出排序）

| # | 动作 | 成本 | 作用 |
|---|---|---|---|
| 1 | **英文 README**（或 `README.en.md` + 顶部语言切换） | 低 | 决定英语语义能否匹配；也决定英语读者点进来会不会立刻关掉 |
| 2 | **补 topics** | 极低 | 打开 GitHub topic 浏览入口，这是新仓库几乎唯一的自然流量 |
| 3 | **设 homepage** | 极低 | 若已有在线服务却空着，等于白丢一个权威外链 |
| 4 | **修主语言误判** | 低 | 见 §四，能让仓库进对应语言的检索池 |
| 5 | **加 prior-art 章节** | 低 | 见 §三，长尾查询的唯一入口 |

---

## 三、自造词是搜索黑洞

`PBV1`、`paper optical backup` 这类自造词在外部世界**搜索量为零**。
适合作为**格式名**出现在正文，**不能占据标题和 description 首位**。

反例（整改前 description）：

```
PBV1: encode any file as printable QR codes; ...
```

正例（整改后）：

```
Paper backup of any file as printable QR codes. Print the pages into the back of a book;
recover the original byte-exact later from phone photos. 738 KB book = 6 pages. PBV1 format, MIT.
```

把自造词降到末尾作格式标识，前面全部用**用户真实会搜的词**。

### 语义场被污染时要绕开

「书里带二维码」在英语世界**清一色指营销型链接二维码**（HybridBook、出版社 bonus content、
大量专利）。想找「书里印全文」的人，搜到的全是「怎么在书里放个链接码」。

**对策**：不要在标题里跟这个语义场硬碰，改用「paper backup / QR code backup / offline
cold storage」这些**有确定含义的通用词**，把「书」作为使用场景写在正文。

---

## 四、GitHub 主语言误判会让人消失

GitHub 的语言统计按**字节数**算，不按重要性算。
一份 256 KB 的第三方 JS 副本，能盖过 35 KB 的全部 Python 实现。

**判定方法**：
```bash
gh api repos/<owner>/<repo>/languages
```

**修法（按可靠性排序）**：
1. **移到 `vendor/` 目录** —— linguist 的 `vendor.yml` 里有 `(^|/)vendors?/`，
   按**目录名**排除，最可靠；
2. `.gitattributes` 加 `vendor/* linguist-vendored linguist-generated` 作兜底；
3. 移动后**记得同步所有 `<script src>` 与文档引用**，否则页面白屏。

⚠️ **已知未解**：经 Git Data API 改 ref 的提交，`/languages` **不会重算**
（实测数小时数值一字未变）。若必须修正，考虑从 CDN 引第三方库，放弃离线可用性。

---

## 五、徽章必须有依据

`tests-7 passing` 这种手写徽章，点开链接就穿帮。**有 CI 才配叫测试徽章**。

最小可用 CI（本项目实际用）：

```yaml
- uses: actions/setup-python@v5
  with: { python-version: "3.12" }
- run: pip install -r requirements.txt pytest
- run: pytest tests/ -v
```

**在 Linux CI 上跑之前，先检查字体/路径的平台假设**。本项目的 `layout.py` 候选字体
全是 Windows/macOS 路径，靠 `ImageFont.load_default(size=)` 兜底 —— 后者需要 Pillow ≥10，
正好被 `requirements.txt` 的 `pillow>=10.0` 保证。**这类隐性依赖不验证，CI 首跑就会红。**

---

## 六、发布通道的坑（本机环境）

- **`git push` 在本机当前环境不可用**，但注意 `git ls-remote` **是通的** ——
  读操作不触发凭据助手，写操作触发。两者卡在不同层，**不能因为"读得通"就以为 push 没问题**。
  - `socks5h` 代理：`TLS connect error: unexpected eof`
  - `http` 代理：**无限期卡死**
  - 根因指向 `credential.helper=manager`（GCM 依赖命名管道）。
  - 完整排查与复核记录见 `E:\claude\shared\troubleshooting\dsh-git-github-access.md` §八。
- **替代通道**：Git Data API（`gh api` 走独立 HTTP 通道，不经 git 传输层）。
  脚本 `tools/gh_api_push_head.py`。
- **PowerShell 传多行含双引号的 commit message 会把引号吞掉**，`git commit` 报
  `pathspec` 错误，**而推送脚本随后仍然推了旧 HEAD** ⇒ 假成功。
  改为写消息文件 + `git commit -F`。
- **推完必须核验远端实际内容**，不能只看脚本打印的 `pushed to main`：
  ```bash
  gh api repos/<owner>/<repo>/contents/<path> --jq '.size'
  ```
- 🔴 **验证类命令要显式断言结果**：我曾因"命令跑完了没卡死"就把
  `fatal: TLS connect error` 当成 push 成功。退出码和预期字符串都要对。

---

## 七、外链必须逐个验证

官网会消失。本轮实测：`www.ollydb.com/paperback/`（PaperBack 官网）已 **404**，
域名变成停放页。挂死链比不挂更伤。

**做法**：写完外链后跑一遍 HTTP 检查，把 404 的降级为「仅提名 + 指向仍在维护的镜像」。

---

## 八、真实瓶颈：stars，而它只能靠外部动作

所有内部整改做完，**stars 仍是 0**。这是排序的根本瓶颈。

唯一突破口是外部引用，且**都属对外发布动作，需用户授权**：

- Show HN（`Show HN: ...`）
- Reddit：`r/DataHoarder`、`r/Backup`、`r/selfhosted`
- Awesome 列表 PR（`awesome-selfhosted`、`awesome-data-hoarding` 等）

**不要假装这一步可以省略。** 打磨 README 能让偶然进来的人留下，
但不能让搜索引擎把仓库排到前面。
