'use strict';

/**
 * 手机端实时扫描。
 *
 * 识别策略直接照搬已验证的 Python 实现
 * （来源研究里的 read_optical_photo.py）：
 *
 *   rim = 62
 *   crop = aligned[y-rim : y1+rim, x-rim : x1+rim]
 *   decoded = detector.detectAndDecode(crop)
 *
 * 关键就是**裁切时向外扩出一圈（rim）**。那一圈是 QR 的静区，
 * 没有静区任何扫码库都读不出来 —— 这是本项目最重要的一条实践教训。
 *
 * 手机场景与"整页对齐"的区别只在于「框在哪」未知，所以这里用
 * 滑动窗口来找框，但**每个窗口都完整保留边界**，等价于 rim 的效果。
 */

const $ = id => document.getElementById(id);
const els = {
  video: $('video'), canvas: $('scan'), frame: $('frame'),
  status: $('status'), got: $('got'), need: $('need'), total: $('total'), bar: $('bar'),
  toggle: $('toggle'), manual: $('manual'), toast: $('toast'),
  sheet: $('sheet'), rTitle: $('rTitle'), rSub: $('rSub'), rStats: $('rStats'),
  rHashWrap: $('rHashWrap'), rHash: $('rHash'), rPreviewWrap: $('rPreviewWrap'),
  rPreview: $('rPreview'), download: $('download'), again: $('again'),
};

const state = {
  packets: new Map(),
  info: null,
  running: false,
  stream: null,
  raf: 0,
  recovering: false,
  frames: 0,
};

let toastTimer = 0;
function toast(message, ms = 1500) {
  els.toast.textContent = message;
  els.toast.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => els.toast.classList.remove('show'), ms);
}

function updateCounters() {
  const got = state.packets.size;
  els.got.textContent = got;
  if (state.info) {
    els.need.textContent = state.info.k;
    els.total.textContent = state.info.n;
    const pct = Math.min(100, (got / state.info.k) * 100);
    els.bar.style.width = pct + '%';
    els.bar.style.background = got >= state.info.k ? 'var(--ok)' : 'var(--accent)';
  }
}

/**
 * 在一帧里扫描所有码。
 *
 * 做法：把帧切成相互重叠的方形窗口。窗口本身是完整的图像边界，
 * 所以窗口内任何位置的码都自带一圈留白 —— 这正是 rim 的作用。
 * 另外先试一次整帧，码很大时一步到位。
 */
function scanFrame(canvas) {
  const width = canvas.width;
  const height = canvas.height;
  const hits = [];
  const seen = new Set();

  const collect = result => {
    if (!result || !result.binaryData || !result.binaryData.length) return false;
    const bytes = Uint8Array.from(result.binaryData);
    const key = [...bytes.slice(0, 48)].join(',');
    if (!seen.has(key)) {
      seen.add(key);
      hits.push(bytes);
    }
    return true;
  };

  const work = document.createElement('canvas');
  const wctx = work.getContext('2d', { willReadFrequently: true });

  const tryBox = (x, y, w, h) => {
    if (w < 100 || h < 100) return false;
    if (x < 0 || y < 0 || x + w > width || y + h > height) return false;
    if (work.width !== w || work.height !== h) {
      work.width = w;
      work.height = h;
    }
    wctx.clearRect(0, 0, w, h);
    wctx.drawImage(canvas, x, y, w, h, 0, 0, w, h);
    const image = wctx.getImageData(0, 0, w, h);
    return collect(jsQR(image.data, w, h, { inversionAttempts: 'attemptBoth' }));
  };

  // 1) 整帧
  const ctx = canvas.getContext('2d', { willReadFrequently: true });
  const full = ctx.getImageData(0, 0, width, height);
  if (collect(jsQR(full.data, width, height, { inversionAttempts: 'attemptBoth' }))) return hits;

  // 2) 重叠方形窗口：边长取短边 1/2，步长取边长的 1/2（50% 重叠）
  const base = Math.min(width, height);
  const size = Math.round(base * 0.5);
  const stepX = Math.max(60, Math.round(size * 0.5));
  const stepY = Math.max(60, Math.round(size * 0.5));
  for (let y = 0; y + size <= height; y += stepY) {
    for (let x = 0; x + size <= width; x += stepX) {
      if (tryBox(x, y, size, size)) return hits;
    }
  }
  return hits;
}

function accept(raw) {
  const parsed = parsePacket(raw);
  if (!parsed) return false;
  if (!state.info) {
    state.info = { k: parsed.k, n: parsed.n, length: parsed.length, digest: parsed.digest };
    els.status.textContent = `已锁定备份：共 ${parsed.n} 个码块，需 ${parsed.k} 个`;
  } else if (parsed.k !== state.info.k || parsed.n !== state.info.n) {
    return false;
  }
  if (state.packets.has(parsed.index)) return false;
  state.packets.set(parsed.index, parsed);
  updateCounters();
  els.frame.classList.add('hit');
  clearTimeout(accept._t);
  accept._t = setTimeout(() => els.frame.classList.remove('hit'), 240);
  return true;
}

async function tryRecover(manual = false) {
  if (state.recovering) return;
  if (!state.info) {
    if (manual) toast('还没读到任何码块');
    return;
  }
  const count = state.packets.size;
  if (count < state.info.k) {
    if (manual) toast(`还差 ${state.info.k - count} 个`);
    els.status.textContent = `已读 ${count} 个，还差 ${state.info.k - count} 个`;
    return;
  }
  state.recovering = true;
  stop();
  els.status.textContent = '码块已凑齐，正在恢复…';
  try {
    const parsed = [...state.packets.values()].sort((a, b) => a.index - b.index);
    const recovered = recoverPackets(parsed);
    const payloadHash = await sha256(recovered.payload);
    const expected = [...recovered.digest].map(b => b.toString(16).padStart(2, '0')).join('');
    showResult({ ok: payloadHash === expected, recovered, payloadHash, expected, count });
  } catch (error) {
    els.status.textContent = '恢复失败：' + error.message;
    toast(error.message, 2600);
    start();
  } finally {
    state.recovering = false;
  }
}

function showResult({ ok, recovered, payloadHash, expected, count }) {
  els.rTitle.textContent = ok ? '恢复成功' : '校验失败';
  els.rTitle.className = ok ? 'pass' : 'fail';
  els.rStats.innerHTML = [
    ['读到码块', count],
    ['恢复门槛 k', recovered.k],
    ['总码块 n', recovered.n],
    ['载荷字节', recovered.length.toLocaleString()],
  ].map(([k, v]) => `<div class="stat"><div class="k">${k}</div><div class="v">${v}</div></div>`).join('');
  els.rHashWrap.style.display = 'block';
  els.rHash.textContent = payloadHash;
  els.rHash.style.color = ok ? 'var(--ok)' : 'var(--bad)';

  const payload = recovered.payload;
  const isBz2 = payload[0] === 0x42 && payload[1] === 0x5a && payload[2] === 0x68;
  els.rSub.textContent = ok
    ? `用 ${count} 个码块恢复出 ${recovered.length.toLocaleString()} 字节，SHA-256 与码块头记录一致。`
      + (isBz2 ? ' 载荷是 bz2 压缩流，请在电脑上解压。' : ' 载荷未压缩，可直接下载。')
    : '恢复出的数据与摘要不符，可能混入了损坏的码块。';

  if (!ok) {
    els.rHash.textContent += `\n(期望 ${expected})`;
    els.rPreviewWrap.style.display = 'none';
  } else {
    els.rPreviewWrap.style.display = 'block';
    if (isBz2) {
      els.rPreview.textContent = '(bz2 压缩流，此处不预览)';
    } else {
      els.rPreview.textContent = new TextDecoder('utf-8', { fatal: false }).decode(payload.subarray(0, 1200)) || '(二进制内容)';
    }
    els.download.onclick = () => {
      const blob = new Blob([payload], { type: 'application/octet-stream' });
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = isBz2 ? 'recovered.bz2' : 'recovered.bin';
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    };
  }
  els.sheet.classList.add('show');
}

function loop() {
  if (!state.running) return;
  const video = els.video;
  if (video.readyState < video.HAVE_CURRENT_DATA) {
    state.raf = requestAnimationFrame(loop);
    return;
  }
  // 分辨率：模块太小则读不出，太大则手机算不动。1600 长边为实测折中。
  const target = 1600;
  const scale = Math.min(1, target / Math.max(video.videoWidth, video.videoHeight));
  const w = Math.round(video.videoWidth * scale);
  const h = Math.round(video.videoHeight * scale);
  const canvas = els.canvas;
  if (canvas.width !== w || canvas.height !== h) {
    canvas.width = w;
    canvas.height = h;
  }
  canvas.getContext('2d', { willReadFrequently: true }).drawImage(video, 0, 0, w, h);

  state.frames++;
  const hits = scanFrame(canvas);
  let accepted = 0;
  for (const raw of hits) if (accept(raw)) accepted++;
  if (accepted) {
    toast(`+${accepted} 个码块`);
    els.status.textContent = state.info
      ? `已读 ${state.packets.size} / 需 ${state.info.k}`
      : '识别中…';
    if (state.info && state.packets.size >= state.info.k) {
      tryRecover();
      return;
    }
  }
  state.raf = requestAnimationFrame(loop);
}

async function start() {
  if (state.running) return;
  els.status.textContent = '正在启动相机…';
  try {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      throw new Error('此浏览器不支持相机，或当前不是 HTTPS');
    }
    const stream = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: { ideal: 'environment' }, width: { ideal: 1920 }, height: { ideal: 1080 } },
      audio: false,
    });
    state.stream = stream;
    els.video.srcObject = stream;
    await els.video.play();
    state.running = true;
    els.toggle.textContent = '暂停';
    els.status.textContent = '把码放进白色方框，逐个扫即可';
    loop();
  } catch (error) {
    els.status.textContent = '相机启动失败：' + error.message;
    toast(error.message, 4000);
  }
}

function stop() {
  state.running = false;
  if (state.raf) cancelAnimationFrame(state.raf);
  state.raf = 0;
  els.toggle.textContent = '继续';
}

els.toggle.addEventListener('click', () => {
  if (state.running) {
    stop();
    els.status.textContent = '已暂停';
  } else if (state.stream) {
    state.running = true;
    els.toggle.textContent = '暂停';
    loop();
  } else {
    start();
  }
});
els.manual.addEventListener('click', () => tryRecover(true));
els.again.addEventListener('click', () => {
  els.sheet.classList.remove('show');
  start();
});
document.addEventListener('visibilitychange', () => {
  if (document.hidden && state.running) {
    stop();
    els.status.textContent = '已暂停（切到后台）';
  }
});

updateCounters();
start();
