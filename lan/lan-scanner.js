'use strict';

const $ = id => document.getElementById(id);
const canvas = document.createElement('canvas');
const ctx = canvas.getContext('2d', {alpha: false});
// 版面不再写死。
//
// 老版本把 columns / total / need 绑在特定书稿的 SHA-256 上（只有那几本能在
// 界面上匹配到），换任何别的 PBV1 备份时 group.id 对不上，网格就整块不渲染 ——
// 只剩进度条，看不到"哪一格已读"。
//
// 现在网格完全由服务端返回的 total / need 现场推导，任何备份都能显示。
const COLUMNS = 4;   // 与 pbv1 layout.py 的每行码位一致（16 开默认 3–4 列）

function layoutFor(group) {
  const total = group.total || 0;
  const need = group.need || 0;
  if (!total) return null;
  // 尽量用 4 列；总数不是 4 的倍数时退到 3 或 5，避免最后一行空太多。
  let columns = COLUMNS;
  if (total % COLUMNS !== 0) {
    if (total % 5 === 0) columns = 5;
    else if (total % 3 === 0) columns = 3;
  }
  return {
    id: group.id,
    name: `备份 ${String(group.id).slice(0, 12)}`,
    columns,
    total,
    need,
    page: 0,
    pageSize: 0,
  };
}
const cameras = [
  {video:$('video'), pick:$('camera'), start:$('start'), stop:$('stop'), stream:null, change:0},
  {video:$('video2'), pick:$('camera2'), start:$('start2'), stop:$('stop2'), stream:null, change:0},
];
const seen = new Map();
let groups = [];
let timer;
let pending;
let nextCamera = 0;
let stateKey = '';
let feedbackTimer;

function status(message) { $('status').textContent = message; }

function meter(group) {
  const container = document.createElement('div');
  container.className = 'meter';
  const track = document.createElement('div');
  track.className = 'meter-track';
  const progress = document.createElement('progress');
  progress.max = group.total;
  progress.value = group.have;
  progress.setAttribute('aria-label',`已读 ${group.have} / ${group.total} 块，恢复门槛 ${group.need}`);
  const marker = document.createElement('span');
  marker.className = 'threshold';
  marker.style.left = `${group.need/group.total*100}%`;
  marker.title = `恢复门槛 ${group.need} 块`;
  track.append(progress,marker);
  const labels = document.createElement('div');
  labels.className = 'meter-text';
  const count = document.createElement('span');
  count.textContent = `已读 ${group.have} / ${group.total} 块`;
  const threshold = document.createElement('span');
  threshold.textContent = `门槛 ${group.need} 块`;
  labels.append(count,threshold);
  container.append(track,labels);
  return container;
}

function render() {
  // 旧版的「版面下拉」用来匹配写死的书稿；现在一律按真实备份现场推导网格。
  // 若下拉被选中且跟当前备份对不上，直接忽略它，保证任何备份都有格子可看。
  const displayed = groups;
  $('empty').hidden = displayed.length > 0 || seen.size > 0;
  $('groups').replaceChildren(...displayed.map(group => {
    const layout = layoutFor(group) || {columns:4, total:group.total, need:group.need, name:`备份 ${String(group.id).slice(0,12)}`};
    const card = document.createElement('article');
    const title = document.createElement('h2');
    title.textContent = layout.name;
    const first = 1;
    const last = group.total;
    const missingNumbers = group.missing.filter(i=>i>=first && i<=last);
    const remaining = Math.max(0,group.need-group.have);
    const heading = document.createElement('div');
    heading.className = 'card-heading';
    const pill = document.createElement('span');
    pill.className = `pill${remaining ? '' : ' is-ready'}`;
    pill.textContent = remaining ? `还差 ${remaining} 块` : '可恢复';
    heading.append(title,pill);
    card.append(heading,meter(group));
    if (group.have >= group.need) {
      const link = document.createElement('a');
      link.href = `/recover/${group.id}`;
      link.textContent = '下载恢复文件';
      card.append(link);
    }
    {
      const note = document.createElement('p');
      note.textContent = `已读 ${group.total-missingNumbers.length} / ${group.total} 格`;
      card.append(note);
      const grid = document.createElement('div');
      grid.className = `blocks ${layout.columns === 5 ? 'five' : 'four'}`;
      grid.setAttribute('aria-label','按纸上顺序排列的码块，绿色为已读');
      const missed = new Set(group.missing);
      for (let i = first; i <= last; i++) {
        const cell = document.createElement('span');
        cell.textContent = String(i).padStart(2,'0');
        cell.classList.toggle('read',!missed.has(i));
        cell.title = missed.has(i) ? '未识别' : '已识别';
        grid.append(cell);
      }
      card.append(grid);
    }
    const missing = document.createElement('p');
    missing.textContent = missingNumbers.length ? `未识别：${missingNumbers.map(i=>String(i).padStart(2,'0')).join('、')}` : '已读齐所有码块';
    card.append(missing);
    return card;
  }));
  $('hits').replaceChildren(...Array.from(seen.values()).slice(-12).reverse().map(hit => {
    const li = document.createElement('li');
    li.textContent = `${hit.format} · ${hit.bytes} 字节${hit.block ? ` · 块 ${hit.block}` : ''}`;
    if (hit.url) {
      let url;
      try { url = new URL(hit.url); } catch {}
      if (url && ['https:', 'http:'].includes(url.protocol)) {
        const link = document.createElement('a');
        link.href = url.href;
        link.textContent = ' ' + url.href;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        li.append(link);
      }
    }
    return li;
  }));
}

function feedback(newHits, camera, ready) {
  if (!newHits.length && !ready) return;
  const blocks = newHits.filter(hit=>hit.block);
  const label = $('scan-feedback');
  label.textContent = ready ? '已达到门槛，可恢复' : blocks.length === 1
    ? `已识别第 ${String(blocks[0].block).padStart(2,'0')} 块`
    : blocks.length ? `新识别 ${blocks.length} 块` : `新识别 ${newHits.length} 个码`;
  label.hidden = false;
  const view = camera === cameras[0] ? $('main-view') : $('second-view');
  view.classList.remove('hit');
  requestAnimationFrame(()=>view.classList.add('hit'));
  clearTimeout(feedbackTimer);
  feedbackTimer = setTimeout(()=>{label.hidden=true;},ready?2400:1300);
  navigator.vibrate?.(ready ? [38,35,38] : 30);
}

async function decodeFrame(camera) {
  const source = camera.stream;
  const video = camera.video;
  if (!source || !video.videoWidth) return;
  const scale = Math.min(1,2560 / Math.max(video.videoWidth,video.videoHeight));
  const width = Math.round(video.videoWidth*scale);
  const height = Math.round(video.videoHeight*scale);
  if (canvas.width !== width || canvas.height !== height) {
    canvas.width = width;
    canvas.height = height;
  }
  ctx.drawImage(video,0,0,width,height);
  const jpeg = quality => new Promise(resolve => canvas.toBlob(resolve,'image/jpeg',quality));
  let frame = await jpeg(.93);
  if (frame?.size > 2_900_000) frame = await jpeg(.87);
  if (camera.stream !== source || !frame) return;
  const response = await fetch('/scan?' + $('format').value,{method:'POST',body:frame});
  const data = await response.json();
  if (!response.ok) throw new Error(data.error);
  const added = [];
  for (const hit of data.hits) if (!seen.has(hit.key)) {
    seen.set(hit.key,hit);
    added.push(hit);
    if (seen.size > 350) seen.delete(seen.keys().next().value);
  }
  const ready = data.groups.some(group=>group.have>=group.need && !groups.some(previous=>previous.id===group.id && previous.have>=previous.need));
  groups = data.groups;
  const key = groups.map(group=>`${group.id}:${group.have}`).join('|');
  if (added.length || key !== stateKey) render();
  feedback(added,camera,ready);
  stateKey = key;
  if (camera.stream === source) status(`扫描中 · 已识别 ${seen.size} 个码`);
}

function schedule() {
  if (timer !== undefined || pending) return;
  const camera = cameras[nextCamera].stream ? cameras[nextCamera] : cameras[1-nextCamera];
  if (!camera.stream) return;
  nextCamera = 1-cameras.indexOf(camera);
  pending = decodeFrame(camera).catch(error=>status(error.message)).finally(()=>{
    pending = undefined;
    if (cameras.some(item=>item.stream)) timer=setTimeout(()=>{timer=undefined;schedule();},180);
  });
}

function stop(camera) {
  camera.change++;
  if (camera.stream) camera.stream.getTracks().forEach(track=>track.stop());
  camera.stream = null;
  camera.video.srcObject = null;
  camera.start.disabled = false;
  camera.stop.disabled = true;
  if (camera === cameras[0]) $('zoom').hidden = true;
  if (camera === cameras[1]) $('second-view').hidden = true;
}

async function refreshDevices() {
  const rear = /\b(back|rear|environment|telephoto|wide)\b|后置|后摄|广角|长焦|主摄|背面/i;
  const front = /\b(front|user|selfie)\b|前置|前摄/i;
  const devices = (await navigator.mediaDevices.enumerateDevices()).filter(d=>d.kind==='videoinput' && d.deviceId && rear.test(d.label) && !front.test(d.label));
  cameras.forEach(camera=>{
    const current = camera.pick.value;
    Array.from(camera.pick.options).filter(option=>option.value.startsWith('id:')).forEach(option=>option.remove());
    devices.forEach((device,index)=>{
      const label = device.label || `摄像头 ${index+1}`;
      camera.pick.add(new Option(label,`id:${device.deviceId}`));
    });
    if (Array.from(camera.pick.options).some(option=>option.value===current)) camera.pick.value=current;
  });
}

function updateZoom() {
  const track = cameras[0].stream?.getVideoTracks()[0];
  const range = track?.getCapabilities?.().zoom;
  $('zoom').hidden = !(range && range.max > range.min);
  if ($('zoom').hidden) {
    $('zoom-note').textContent = '当前镜头未开放网页变焦。可在上方选择浏览器列出的其他后置镜头。';
    return;
  }
  const actual = track.getSettings().zoom ?? range.min;
  const slider = $('zoom-range');
  slider.min = range.min;
  slider.max = range.max;
  slider.step = range.step || 'any';
  slider.value = actual;
  $('zoom-value').textContent = `${Number(actual.toFixed(2))}×`;
  $('zoom-note').textContent = '变焦由手机相机处理，是否启用独立长焦取决于设备。';
  const presets = [0.5,0.6,1,2,3,5,10].filter(value=>value>=range.min-.001 && value<=range.max+.001);
  $('zoom-presets').replaceChildren(...presets.map(value=>{
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = `${value}×`;
    button.setAttribute('aria-pressed',String(Math.abs(actual-value)<.08));
    button.addEventListener('click',()=>changeZoom(value));
    return button;
  }));
}

async function changeZoom(value) {
  const track = cameras[0].stream?.getVideoTracks()[0];
  const range = track?.getCapabilities?.().zoom;
  if (!range) return;
  const zoom = Math.max(range.min,Math.min(range.max,value));
  try {
    await track.applyConstraints({...track.getConstraints(),advanced:[{zoom}]});
    if (cameras[0].stream?.getVideoTracks()[0]!==track) return;
    updateZoom();
    const actual = track.getSettings().zoom;
    if (actual === undefined || Math.abs(actual-zoom)>Math.max(range.step || 0,.08)) {
      $('zoom-note').textContent = '相机未确认所选倍率，请以当前显示值为准。';
    }
  } catch {
    if (cameras[0].stream?.getVideoTracks()[0]===track) {
      updateZoom();
      $('zoom-note').textContent='当前镜头无法应用所选倍率。';
    }
  }
}

async function start(camera) {
  stop(camera);
  const marker = camera.change;
  camera.start.disabled = true;
  if (camera === cameras[1]) $('second-status').textContent = '正在连接第二路…';
  try {
    if (!navigator.mediaDevices?.getUserMedia) throw new Error('浏览器需要信任此 HTTPS 地址');
    const pick = camera.pick.value;
    const input = pick.startsWith('id:') ? {deviceId:{exact:pick.slice(3)}} : {facingMode:{exact:'environment'}};
    const options = {...input,width:{ideal:2560},height:{ideal:1920}};
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({audio:false,video:{...options,zoom:true}});
    } catch (error) {
      if (error.name!=='NotAllowedError' || marker!==camera.change) throw error;
      stream = await navigator.mediaDevices.getUserMedia({audio:false,video:options});
    }
    if (marker !== camera.change) {
      stream.getTracks().forEach(track=>track.stop());
      return;
    }
    const track = stream.getVideoTracks()[0];
    if (track.getSettings().facingMode === 'user') {
      stream.getTracks().forEach(item=>item.stop());
      throw new Error('浏览器未提供所选后置镜头。');
    }
    const other = cameras[1-cameras.indexOf(camera)].stream?.getVideoTracks()[0];
    const id = track.getSettings().deviceId;
    if (id && id === other?.getSettings().deviceId) {
      stream.getTracks().forEach(item=>item.stop());
      throw new Error('浏览器分配了同一镜头。请选另一个具体设备。');
    }
    camera.stream = stream;
    camera.video.srcObject = stream;
    if (camera === cameras[1]) $('second-view').hidden = false;
    await camera.video.play();
    camera.stop.disabled = false;
    if (camera === cameras[1]) $('second-status').textContent = '第二路已开启，两路共用扫描结果。';
    else { status('正在扫描'); updateZoom(); }
    track.addEventListener('ended',()=>{
      if (camera.stream !== stream) return;
      stop(camera);
      if (camera === cameras[1]) $('second-status').textContent = '第二路已被设备关闭。';
      else status('主相机已被设备关闭');
    });
    schedule();
    refreshDevices().catch(()=>{});
  } catch (error) {
    if (marker !== camera.change) return;
    stop(camera);
    const message = error.name === 'NotAllowedError' ? '请允许相机权限' : error.message;
    if (camera === cameras[1]) $('second-status').textContent = `第二路无法启动：${message}`;
    else status(`相机无法启动：${message}`);
  }
}

cameras.forEach((camera,index)=>{
  camera.start.addEventListener('click',()=>start(camera));
  camera.stop.addEventListener('click',()=>{
    stop(camera);
    if (index) $('second-status').textContent='第二路已关闭';
    else status(cameras[1].stream?'第二路扫描中':'已暂停');
  });
  camera.pick.addEventListener('change',()=>{if (camera.stream) start(camera);});
});
$('zoom-range').addEventListener('change',event=>changeZoom(Number(event.target.value)));
$('clear').addEventListener('click',async()=>{
  $('clear').disabled = true;
  cameras.forEach(stop);
  clearTimeout(timer);
  timer = undefined;
  await pending;
  try {
    const response = await fetch('/reset',{method:'POST'});
    if (!response.ok) throw new Error('清空失败，请刷新页面');
    seen.clear();
    groups = [];
    stateKey = '';
    clearTimeout(feedbackTimer);
    $('scan-feedback').hidden = true;
    $('second-status').textContent='第二路已关闭';
    render();
    status('已清空');
  } catch (error) { status(error.message); }
  finally { $('clear').disabled=false; }
});
window.addEventListener('pagehide',()=>cameras.forEach(stop));
render();
