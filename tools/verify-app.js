'use strict';
// 现场验证页的 UI 层。解码逻辑在 pbv1-core.js 里，两页共用。

const PAGES = [1, 2, 3, 4, 5, 6].map(i => `../examples/build-0.212/datapage-0${i}.png`);
const EXPECTED_SHA = '81300b79e8a8d65ac530a97578417d06137e3bbc90622a10a65e5036183d2500';

const el = id => document.getElementById(id);
const logLines = [];
function log(message) {
  logLines.push(message);
  el('log').textContent = logLines.join('\n');
  el('logPanel').style.display = 'block';
}
function setStep(name, state, detail) {
  const li = document.querySelector(`[data-step="${name}"]`);
  if (!li) return;
  const icon = li.querySelector('.ico');
  icon.className = 'ico ' + state;
  icon.textContent = state === 'ok' ? '✓' : state === 'bad' ? '✗' : state === 'running' ? '◐' : '○';
  if (detail !== undefined) {
    let node = li.querySelector('.detail');
    node.innerHTML = detail;
  }
}
function progress(done, total, label) {
  el('bar').style.width = `${(done / total) * 100}%`;
  el('progress').textContent = label || '';
}
function verdict(pass, title, bodyHtml) {
  const box = el('verdict');
  box.className = 'verdict show ' + (pass ? 'pass' : 'fail');
  el('vTitle').textContent = title;
  el('vBody').innerHTML = bodyHtml;
}

function loadImage(url) {
  return new Promise((resolve, reject) => {
    const image = new Image();
    image.onload = () => resolve(image);
    image.onerror = () => reject(new Error('无法加载 ' + url));
    image.src = url + '?t=' + Date.now();
  });
}

async function run() {
  el('run').disabled = true;
  el('verdict').className = 'verdict';
  el('statsPanel').style.display = 'none';
  logLines.length = 0;
  el('log').textContent = '';
  ['load', 'scan', 'parse', 'recover', 'hash', 'decompress'].forEach(s => setStep(s, 'pending', undefined));
  progress(0, 6, '开始…');

  try {
    if (typeof jsQR !== 'function') throw new Error('jsQR 未加载，请确认 vendor/jsQR.js 存在');

    // 1. 读取页图
    setStep('load', 'running');
    const images = [];
    for (let i = 0; i < PAGES.length; i++) {
      images.push(await loadImage(PAGES[i]));
      progress((i + 1) / PAGES.length * 15, 100, `已加载 ${i + 1}/${PAGES.length} 页`);
    }
    setStep('load', 'ok', `读取 ${images.length} 张页图，每张 ${images[0].naturalWidth}×${images[0].naturalHeight}px`);
    log(`加载 ${images.length} 张页图`);

    // 2. 扫描
    setStep('scan', 'running');
    const allCodes = new Map();
    for (let i = 0; i < images.length; i++) {
      const data = imageToImageData(images[i]);
      const codes = scanPage(data);
      for (const bytes of codes) {
        const signature = [...bytes].join(',');
        if (!allCodes.has(signature)) allCodes.set(signature, bytes);
      }
      log(`第 ${i + 1} 页：识别出 ${codes.length} 个二维码`);
      progress(15 + (i + 1) / images.length * 40, 100, `扫描第 ${i + 1}/${images.length} 页…`);
      await new Promise(r => setTimeout(r, 0));
    }
    const rawCodes = [...allCodes.values()];
    setStep('scan', 'ok', `共识别 ${rawCodes.length} 个不同的二维码`);
    if (!rawCodes.length) throw new Error('没有识别到任何二维码');

    // 3. 解析与 CRC
    setStep('parse', 'running');
    const parsed = [];
    let rejected = 0;
    for (const bytes of rawCodes) {
      const item = parsePacket(bytes);
      if (item) parsed.push(item);
      else rejected++;
    }
    const uniqueIndex = new Set(parsed.map(p => p.index));
    const sample = parsed[0];
    setStep('parse', 'ok',
      `通过校验 ${parsed.length} 个（序号去重 ${uniqueIndex.size} 个），` +
      `拒绝 ${rejected} 个${rejected ? '（页面文字误识别，已过滤）' : ''}<br>` +
      `<span class="detail">k=${sample.k} n=${sample.n} length=${sample.length}</span>`);
    log(`解析：有效 ${parsed.length}，拒绝 ${rejected}`);
    if (!parsed.length) throw new Error('没有任何码块通过 CRC 与头部校验');
    progress(62, 100, '校验完成');

    // 4. 纠删恢复
    setStep('recover', 'running');
    const recovered = recoverPackets(parsed);
    setStep('recover', 'ok',
      `收集到 ${uniqueIndex.size} 个码块，需要 ${recovered.k} 个即可恢复 ` +
      `（可再承受 ${uniqueIndex.size - recovered.k} 个丢失）`);
    log(`恢复载荷 ${recovered.payload.length} 字节`);

    // 5. SHA-256
    setStep('hash', 'running');
    const payloadHash = await sha256(recovered.payload);
    const expectedPayloadHash = [...recovered.digest].map(b => b.toString(16).padStart(2, '0')).join('');
    const headlineHash = el('srcNote');
    if (payloadHash !== expectedPayloadHash) {
      throw new Error(`载荷 SHA-256 不符：${payloadHash} ≠ ${expectedPayloadHash}`);
    }
    setStep('hash', 'ok', `逐字节一致 ✓`);
    log(`载荷 SHA-256 = ${payloadHash}`);

    // 6. 解压（bz2 在浏览器里不可用，明确说明而不是假装成功）
    setStep('decompress', 'running', '');
    let decompressedNote = '';
    if (recovered.payload[0] === 0x42 && recovered.payload[1] === 0x5a && recovered.payload[2] === 0x68) {
      setStep('decompress', 'ok',
        '浏览器不内置 bz2 解压器。<strong>此处只验证到压缩层</strong>；' +
        '解压后的最终文件应与源文件 SHA-256 一致，由 Python 端 <code>--expect</code> 校验。');
      decompressedNote = 'payload 是 bz2 流，未在浏览器内解压';
    } else {
      setStep('decompress', 'ok', '载荷未压缩，即为原始字节');
    }

    // 结论
    const stats = [
      ['识别到的二维码', rawCodes.length],
      ['通过 CRC 的码块', parsed.length],
      ['去重后码块', uniqueIndex.size],
      ['恢复门槛 k', recovered.k],
      ['总码块 n', recovered.n],
      ['载荷字节', recovered.payload.length.toLocaleString()],
    ];
    el('stats').innerHTML = stats.map(([k, v]) =>
      `<div class="stat"><div class="k">${k}</div><div class="v">${v}</div></div>`).join('');
    el('hashNote').innerHTML =
      `<strong>载荷 SHA-256</strong><div class="hash ok">${payloadHash}</div>`
      + `<div class="detail" style="margin-top:10px">与码块头部记录一致：✓</div>`
      + (decompressedNote ? `<div class="detail">注：${decompressedNote}</div>` : '');
    el('statsPanel').style.display = 'block';

    verdict(true, '验证通过：码图可以逐字节还原原始载荷',
      `从 6 张页面图里读出了 <strong>${parsed.length}</strong> 个有效码块（n=${recovered.n}），`
      + `用其中 <strong>${recovered.k}</strong> 个即可重建全部数据，`
      + `恢复出的载荷 SHA-256 与码块头记录完全一致。`
      + `<div class="detail" style="margin-top:8px">这意味着：即使丢掉 ${recovered.n - recovered.k} 个码块（整整一页多），依然能完整还原。</div>`);
    progress(100, 100, '完成');

    // 附：擦除演示
    log(`\n[擦除演示] 丢弃前 ${recovered.n - recovered.k} 个码块后尝试恢复…`);
    try {
      const sorted = [...parsed].sort((a, b) => a.index - b.index).slice(recovered.n - recovered.k);
      const again = recoverPackets(sorted);
      const againHash = await sha256(again.payload);
      log(againHash === payloadHash
        ? `  仍成功恢复，SHA-256 一致 ✓`
        : `  恢复结果不一致 ✗`);
    } catch (error) {
      log(`  擦除演示失败：${error.message}`);
    }
  } catch (error) {
    log('\n错误：' + error.message);
    verdict(false, '验证失败', error.message +
      '<div class="detail" style="margin-top:8px">' +
      '若是图片加载失败：本页需通过本地服务器打开（如 <code>python -m http.server</code>），' +
      '直接双击 file:// 打开时浏览器会阻止读取仓库内的图片。</div>');
  } finally {
    el('run').disabled = false;
  }
}

el('run').addEventListener('click', run);
el('refetch').addEventListener('click', () => {
  el('srcNote').textContent = '已强制跳过缓存，下次验证会重新下载图片';
  run();
});

// file:// 直接打开时，浏览器会以 CORS 为由拒绝读取仓库内的图片。
// 与其让人一头雾水地点了没反应，不如当场说清楚该怎么办。
if (location.protocol === 'file:') {
  const warn = document.createElement('div');
  warn.className = 'verdict show';
  warn.style.borderColor = 'var(--warn)';
  warn.innerHTML =
    '<h3 style="color:var(--warn)">请通过本地服务器打开</h3>' +
    '你正在用 <code>file://</code> 直接打开本页，浏览器出于安全策略会阻止读取仓库里的图片。' +
    '<div class="detail" style="margin-top:8px">在仓库根目录执行下面任一条命令，然后访问 ' +
    '<code>http://127.0.0.1:8000/tools/verify.html</code>：</div>' +
    '<pre style="margin-top:10px">python -m http.server 8899\n# 然后打开 http://127.0.0.1:8899/tools/verify.html</pre>';
  el('verdict').after(warn);
}

el('srcNote').textContent = location.protocol === 'file:' ? '需经 HTTP 打开' : '就绪';
