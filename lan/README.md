# 手机扫码服务（lan/）

在手机浏览器里打开一个页面，调用摄像头扫纸上的码，服务端用 **zxing** 解码，
凑够码块后直接下载恢复出的文件。

在线实例：<https://paper.corvinyu.com/>

---

## 为什么是服务端解码

这是本项目最反直觉、也最关键的工程结论：

| 解码器 | 同一张整页码图（4370×6142） |
|---|---|
| **jsQR**（浏览器端，纯 JS） | **0–1 个** |
| **zxingcpp**（服务端） | **15 个** |
| zxingcpp 读全部 6 页 | **88 / 88** |

浏览器里跑 jsQR 时，能"看见"二维码但读不出字节（模块被插值糊掉）。
所以本服务的架构是：**浏览器只负责抓帧并 POST 一张 JPEG，解码全部交给服务端**。

> 别试图在浏览器里重写这套解码逻辑 —— 试过，读不出来。

---

## 两种运行模式

### A. 隧道模式（推荐，用于长期在线）

TLS 由 Cloudflare 终结，服务只监听本机回环，**手机端不需要安装任何证书**。

```bash
python lan_scanner.py --tunnel \
    --public-url https://paper.corvinyu.com/ \
    --scan-port 18082 \
    --minutes 0          # 0 = 常驻
```

访问：`https://paper.corvinyu.com/`

### B. 局域网模式（无公网时）

服务自己签一张临时 CA，起两个端口：8765 提供证书安装页，8766 是 HTTPS 扫描页。
**手机必须连同一个 Wi-Fi，且要先安装临时 CA 证书**，否则浏览器不给相机权限。

```bash
python lan_scanner.py --ip 192.168.9.18 --setup-port 8765 --scan-port 8766
```

访问：先开 `http://192.168.9.18:8765/` 装证书，再开 `https://192.168.9.18:8766/`

---

## 部署到 Mac mini（沿用现有 CF Tunnel）

前提：Mac mini 上已有 `macmini-tunnel` 与 Caddy，参考 `devices/mac-mini.md`。

```bash
# 1. 建目录与 venv（用 uv，CPython 3.13）
APP=~/server/apps/paper-scanner
mkdir -p $APP/logs
uv venv $APP/.venv --python 3.13
uv pip install --python $APP/.venv/bin/python zxing-cpp cryptography Pillow

# 2. 放代码（lan_scanner.py / paper_verifier.py / lan-scanner.* 五个文件）

# 3. launchd 常驻
cat > ~/Library/LaunchAgents/com.corvinyu.paper-scanner.plist <<'PLIST'
...（见下）
PLIST
launchctl load ~/Library/LaunchAgents/com.corvinyu.paper-scanner.plist

# 4. 隧道 ingress 增加一条（加在 http_status:404 兜底之前）
#    - hostname: paper.corvinyu.com
#      service: http://127.0.0.1:18082

# 5. DNS：CNAME paper -> <tunnel-id>.cfargotunnel.com，proxied

# 6. 重启隧道
launchctl kickstart -k gui/$(id -u)/homebrew.mxcl.cloudflared
```

> ⚠️ **两个已知坑**
> 1. `cloudflared tunnel route dns` 会用 `~/.cloudflared/cert.pem` 的 zone 建记录。
>    如果 cert.pem 绑的是旧域名（如 `.icu`），它会建成 `paper.xxx.旧域名` 这种**错记录**。
>    必须改用对应域名的 DNS token 直接调 API，或在面板手动加。
> 2. 新增 ingress 后**必须重启隧道**才生效；重启会让既有路由短暂中断几秒。

---

## 交互说明

- **一帧读多个码**：`zxing.read_barcodes()` 本身返回列表，靠得近的一张照片能同时读出十几个码，不需要额外切帧。
- **位置网格**：页面按服务端返回的 `total` / `need` 现场生成格子，绿色表示该码块已读到。
  旧版本把版面写死在特定书稿的 SHA-256 上，换书就看不到网格 —— 现在任何备份都能显示。
- **合并扫描**：两路后置镜头可以同时开，结果合并到同一个会话。
- **凑够门槛即可恢复**：`need` 是 `k`（数据块数），不是总数 `n`。
  所以即使有 `n-k` 个码没能读到（比如某页拍糊了），照样能恢复。

---

## 安全设计

- 会话 cookie `paper_scan`（`Secure` / `HttpOnly` / `SameSite=Strict`），每个浏览器独立累积码块。
- `POST /scan` 校验 `Origin`，只放行配置的公开地址与回环地址，防止任意网页跨站灌图。
- `CSP` / `X-Content-Type-Options` / `Referrer-Policy` 均收紧。
- 上传体积上限 3 MB，解压输出上限 16 MiB。
- 图像只在本机内存里解码，**不落盘、不外传**。

---

## 局限

- 服务**不加密内容**：码图肉眼可见，需要保密请先自行加密再编码。
- 恢复结果若仍是 bz2 流（`.bz2`），需在电脑上解压；浏览器没有内置 bz2 解压器。
- Mac mini 会睡眠（`power.pause_in_sleep: true`），睡眠期间公网不可达。
  长期在线若要严格保障，应放到 VPS。
