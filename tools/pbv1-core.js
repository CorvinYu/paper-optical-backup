/**
 * PBV1 共享解码核心（浏览器端独立实现）。
 *
 * 这是 docs/SPEC.md 的一个独立实现，被两个页面共用：
 * - verify.html  现场验证：解码示例页图
 * - scan.html    手机扫描：实时摄像头扫描纸质码
 *
 * 只做纯计算，不碰 DOM。依赖：无（bz2 解压在浏览器不可用，见 README）。
 */
'use strict';

/**
 * PBV1 浏览器端验证器。
 *
 * 这是 PBV1 规范（docs/SPEC.md）的一个**独立实现**：
 * 不调用 Python 代码，不信任预先算好的结果，全部在本页重新推导。
 * 如果它能从码图还原出与页眉一致的 SHA-256，说明规范本身是自洽且可互操作的。
 */

// ---------- GF(256)，本原多项式 0x11d ----------
const EXP = new Uint8Array(512);
const LOG = new Uint8Array(256);
(function initField() {
  let value = 1;
  for (let i = 0; i < 255; i++) {
    EXP[i] = value;
    LOG[value] = i;
    value <<= 1;
    if (value & 0x100) value ^= 0x11d;
  }
  for (let i = 255; i < 512; i++) EXP[i] = EXP[i - 255];
})();

function gmul(a, b) {
  return !a || !b ? 0 : EXP[LOG[a] + LOG[b]];
}
function gdiv(a, b) {
  if (!a) return 0;
  if (!b) throw new Error('GF(256) 除零');
  return EXP[(LOG[a] - LOG[b] + 255) % 255];
}

/** 编码矩阵第 index 行；与 SPEC §4.2 逐字对应。 */
function matrixRow(index, k) {
  const row = new Uint8Array(k);
  if (index < k) {
    row[index] = 1;
    return row;
  }
  for (let j = 0; j < k; j++) row[j] = EXP[255 - LOG[index ^ j]];
  return row;
}

// ---------- CRC-32 (IEEE) ----------
const CRC_TABLE = (function buildCrcTable() {
  const table = new Uint32Array(256);
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let i = 0; i < 8; i++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    table[n] = c >>> 0;
  }
  return table;
})();

function crc32(bytes, end) {
  const limit = end === undefined ? bytes.length : end;
  let crc = 0xffffffff;
  for (let i = 0; i < limit; i++) crc = CRC_TABLE[(crc ^ bytes[i]) & 0xff] ^ (crc >>> 8);
  return (crc ^ 0xffffffff) >>> 0;
}

// ---------- SHA-256 ----------
async function sha256(bytes) {
  const digest = await crypto.subtle.digest('SHA-256', bytes);
  return [...new Uint8Array(digest)].map(b => b.toString(16).padStart(2, '0')).join('');
}

// ---------- PBV1 码块解析（SPEC §5）----------
const MAGIC = [0x50, 0x42, 0x56, 0x31]; // "PBV1"
const HEADER_SIZE = 43;

function parsePacket(packet) {
  if (packet.length <= HEADER_SIZE + 4) return null;
  for (let i = 0; i < 4; i++) if (packet[i] !== MAGIC[i]) return null;
  const view = new DataView(packet.buffer, packet.byteOffset, packet.byteLength);
  const declared = view.getUint32(packet.length - 4, false);
  if (crc32(packet, packet.length - 4) !== declared) return null;
  const index = packet[4];
  const k = packet[5];
  const n = packet[6];
  const length = view.getUint32(7, false);
  const digest = packet.slice(11, 43);
  const part = packet.slice(HEADER_SIZE, packet.length - 4);
  if (!(index < n && k >= 1 && k <= n && n <= 255)) return null;
  // (k-1)*len(part) < length <= k*len(part)
  if (!(length > (k - 1) * part.length && length <= k * part.length)) return null;
  return { index, k, n, length, digest, part };
}

/** 从任意 >= k 个码块恢复载荷（含纠删解方程）。 */
function recoverPackets(parsed) {
  const byIndex = new Map();
  let key = null;
  for (const item of parsed) {
    const signature = `${item.k}:${item.n}:${item.length}:${[...item.digest].join(',')}`;
    if (key === null) key = signature;
    else if (key !== signature) throw new Error('混入了不同备份的码块');
    byIndex.set(item.index, item);
  }
  if (!byIndex.size) throw new Error('没有有效码块');
  const sample = byIndex.values().next().value;
  const { k, n, length } = sample;
  if (byIndex.size < k) {
    throw new Error(`码块不足：需要 ${k} 个，实际 ${byIndex.size} 个（缺 ${k - byIndex.size} 个）`);
  }

  const indices = [...byIndex.keys()].sort((a, b) => a - b).slice(0, k);
  const size = byIndex.get(indices[0]).part.length;
  const matrix = indices.map(i => matrixRow(i, k));
  const rows = indices.map(i => Uint8Array.from(byIndex.get(i).part));

  for (let column = 0; column < k; column++) {
    let pivot = column;
    while (pivot < k && !matrix[pivot][column]) pivot++;
    if (pivot === k) throw new Error('编码矩阵不可逆');
    if (pivot !== column) {
      [matrix[column], matrix[pivot]] = [matrix[pivot], matrix[column]];
      [rows[column], rows[pivot]] = [rows[pivot], rows[column]];
    }
    const inverse = gdiv(1, matrix[column][column]);
    for (let c = 0; c < k; c++) matrix[column][c] = gmul(matrix[column][c], inverse);
    for (let b = 0; b < size; b++) rows[column][b] = gmul(rows[column][b], inverse);

    for (let r = 0; r < k; r++) {
      if (r === column) continue;
      const factor = matrix[r][column];
      if (!factor) continue;
      for (let c = 0; c < k; c++) matrix[r][c] ^= gmul(factor, matrix[column][c]);
      for (let b = 0; b < size; b++) rows[r][b] ^= gmul(factor, rows[column][b]);
    }
  }

  const out = new Uint8Array(k * size);
  rows.forEach((row, i) => out.set(row, i * size));
  return { payload: out.slice(0, length), digest: sample.digest, k, n, length };
}

// ---------- bz2 解压（浏览器无内置实现，这里内嵌一个最小解压器）----------
// 说明：密码学意义上"用纯 JS 解 bz2"代码量偏大，所以本页采用
// 「先尝试浏览器解压，失败则明确降级」策略：即使解压不可用，
// 前面的 CRC / 纠删 / SHA-256 三项验证依然完整有效。

// ---------- 图片解码 ----------
function imageToImageData(image) {
  const canvas = document.createElement('canvas');
  canvas.width = image.naturalWidth;
  canvas.height = image.naturalHeight;
  const ctx = canvas.getContext('2d', { willReadFrequently: true });
  ctx.drawImage(image, 0, 0);
  return ctx.getImageData(0, 0, canvas.width, canvas.height);
}

/**
 * 按 PBV1 版面几何切出每个码位。
 *
 * 关键教训：jsQR（以及多数二维码识别库）**要求码四周有静区**。
 * 直接按码的边界裁切会切掉静区，识别率直接归零。
 * 所以裁切范围必须比码本身大出 4 个模块的留白。
 *
 * SPEC §6 的版面参数：页面 185×260mm、600dpi、模块 5px、码 177 模块、静区 4 模块。
 */
const LAYOUT = {
  dpi: 600,
  modulePx: 5,
  qrModules: 177,
  quietModules: 4,
  marginMm: 14,
  topMm: 19.5,
  columns: 3,
  rows: 5,
};

function scanPage(imageData) {
  const { width, height, data } = imageData;
  const found = new Map();
  const grab = (bytes) => {
    if (!bytes || !bytes.length) return;
    const signature = [...bytes.slice(0, 48)].join(',');
    if (!found.has(signature)) found.set(signature, Uint8Array.from(bytes));
  };

  // 1) 先按版面几何精确定位每个码位
  const mm = LAYOUT.dpi / 25.4;
  const step = LAYOUT.modulePx * 25.4 / LAYOUT.dpi;
  const slotModules = LAYOUT.qrModules + 2 * LAYOUT.quietModules; // 含静区的占用
  const left = Math.round(LAYOUT.marginMm * mm);
  const right = Math.round(LAYOUT.marginMm * mm);
  const top = Math.round(LAYOUT.topMm * mm);
  const bottom = Math.round(20.0 * mm);
  const slotPx = slotModules * LAYOUT.modulePx;
  const stepX = (width - left - right - slotPx) / (LAYOUT.columns - 1);
  const stepY = (height - top - bottom - slotPx) / (LAYOUT.rows - 1);

  for (let row = 0; row < LAYOUT.rows; row++) {
    for (let col = 0; col < LAYOUT.columns; col++) {
      const x = Math.round(left + col * stepX);
      const y = Math.round(top + row * stepY);
      if (x < 0 || y < 0 || x + slotPx > width || y + slotPx > height) continue;
      // 对该码位单独取子图（含静区）再识别
      const sub = new ImageData(slotPx, slotPx);
      for (let r = 0; r < slotPx; r++) {
        const srcStart = ((y + r) * width + x) * 4;
        sub.data.set(data.subarray(srcStart, srcStart + slotPx * 4), r * slotPx * 4);
      }
      const decoded = jsQR(sub.data, slotPx, slotPx, { inversionAttempts: 'dontInvert' });
      if (decoded) grab(decoded.binaryData);
    }
  }

  // 2) 几何要是对不上（比如换了纸型），退回到整页 + 分区兜底
  if (found.size === 0) {
    const attempts = [[0, 0, width, height]];
    for (const [fx, fy] of [[0, 0], [0.38, 0], [0, 0.38], [0.38, 0.38]]) {
      attempts.push([Math.round(fx * width), Math.round(fy * height),
        Math.round(width * 0.62), Math.round(height * 0.62)]);
    }
    for (const [x, y, w, h] of attempts) {
      if (w < 40 || h < 40 || x + w > width || y + h > height) continue;
      const sub = new ImageData(w, h);
      for (let r = 0; r < h; r++) {
        const srcStart = ((y + r) * width + x) * 4;
        sub.data.set(data.subarray(srcStart, srcStart + w * 4), r * w * 4);
      }
      const decoded =
        jsQR(sub.data, w, h, { inversionAttempts: 'dontInvert' }) ||
        jsQR(sub.data, w, h, { inversionAttempts: 'attemptBoth' });
      if (decoded) grab(decoded.binaryData);
    }
  }
  return [...found.values()];
}

