# tools

| 文件 | 用途 |
|---|---|
| `verify.html` | **现场验证页**：在浏览器里真实解码示例码页 |
| `verify-app.js` | 验证逻辑，含 PBV1 的一个**独立 JavaScript 实现** |
| `pbv1-core.js` | 共享解码核心（两页共用，纯计算无 DOM） |
| `jsQR.js` | [jsQR](https://github.com/cozmo/jsQR) 1.4.0（Apache-2.0），本地副本，离线可用。**已移到 [`../vendor/`](../vendor/)**，GitHub 才会按目录名把它认作第三方代码 |
| `gh_api_push.py` | `git push` 卡死时的替代通道（走 GitHub Data API） |
| ⚠️ `scan.html` + `scan.js` | **已作废**：浏览器端 jsQR 实时扫描，整页读不出码。保留作反面教材，可用实现见 [`../lan/`](../lan/) |

## 打开方式

在**仓库根目录**起一个本地服务器（浏览器不允许 `file://` 读取本地图片）：

```bash
python -m http.server 8899
```

然后访问 <http://127.0.0.1:8899/tools/verify.html>，点「开始验证」。

## 它验证了什么

页面会在你的机器上真实执行，不依赖任何服务器：

1. 读取 `examples/build-0.212/` 的 6 张页图；
2. 用 jsQR 逐码识别（按 SPEC 的版面几何切出每个码位，**必须带 4 模块静区**）；
3. 用 `verify-app.js` 里独立实现的 PBV1 解析器校验 CRC 与头部；
4. 用独立实现的 GF(256) 解方程做纠删恢复；
5. 用浏览器原生 `crypto.subtle` 计算 SHA-256，与码块头记录比对。

这是一次**跨语言互操作验证**：Python 编码、JavaScript 解码。
如果两边的 SHA-256 一致，说明规范本身是自洽的，不依赖某一种实现。

## 已知限制

- **不解 bz2**：浏览器没有内置 bz2 解压器，页面只验证到压缩层（会明确标注）。
  解压后与源文件的一致性由 Python 端 `python pbv1_cli.py decode --expect` 校验。
- **测的是数字图像**：它证明「码图 → 字节」这条链可走通，
  **不**证明纸面打印与手机实拍同样可靠。后者取决于打印机、纸张与拍摄条件，
  实体记录见 [../docs/MEASUREMENTS.md](../docs/MEASUREMENTS.md)。
