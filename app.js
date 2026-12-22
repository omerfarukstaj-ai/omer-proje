const $ = s => document.querySelector(s);
const lower = s => s.toLocaleLowerCase('en');
const byName = list => [...list].sort((a, b) => a.name.localeCompare(b.name));
const esc = v => String(v).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

// cpu.csv içinde supported_ram sütunu yoksa soketten çıkarılır
const SOCKET_RAM = {
  'AM5': 'DDR5', 'LGA 1851': 'DDR5', 'LGA 1700': 'DDR4,DDR5', 'LGA 1151': 'DDR3,DDR4',
  'LGA 1200': 'DDR4', 'AM4': 'DDR4', 'TRX40': 'DDR4', 'X399': 'DDR4', 'AM3': 'DDR2,DDR3'
};
const NUMBERS = ['score', 'power', 'watt', 'vram', 'ram_slots', 'modules'];
let lists;

// Tırnaklı alanları, virgülleri, BOM ve CRLF'yi destekler; ";" ayraçlı (Excel TR) dosyayı da okur
function parseCSV(text) {
  text = text.replace(/^\uFEFF/, '');
  const first = text.split('\n')[0];
  const sep = first.includes(';') && !first.includes(',') ? ';' : ',';
  const rows = [];
  let row = [], cell = '', quoted = false;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (quoted) {
      if (ch !== '"') cell += ch;
      else if (text[i + 1] === '"') { cell += '"'; i++; }
      else quoted = false;
    } else if (ch === '"' && !cell) quoted = true;
    else if (ch === sep) { row.push(cell); cell = ''; }
    else if (ch === '\n') { row.push(cell); rows.push(row); row = []; cell = ''; }
    else if (ch !== '\r') cell += ch;
  }
  if (cell || row.length) { row.push(cell); rows.push(row); }
  const head = rows.shift().map(h => h.trim());
  return rows.map(r => Object.fromEntries(head.map((h, i) => {
    const v = (r[i] || '').trim();
    const empty = v === '' || v === 'N/A';
    return [h, empty ? null : NUMBERS.includes(h) ? Number(v) : v];
  })));
}

async function readCSV(file, required) {
  // no-store: tarayıcı önbelleği; ?v=: GitHub Pages CDN önbelleği
  const response = await fetch(`data/${file}.csv?v=${Date.now()}`, { cache: 'no-store' });
  if (!response.ok) throw new Error(`${file}.csv okunamadı (HTTP ${response.status})`);
  const rows = parseCSV(await response.text())
    .filter(r => required.every(c => r[c] !== null && r[c] !== undefined && !Number.isNaN(r[c])));
  if (!rows.length) throw new Error(`${file}.csv içinde geçerli satır yok. Sütunları kontrol et: ${required.join(', ')}`);
  return rows;
}

async function loadData() {
  const [cpu, mobo, ram, gpu, psu] = await Promise.all([
    readCSV('cpu', ['name', 'brand', 'socket', 'power', 'score']),
    // RAM tipi veya slot sayısı boş olan anakartlar test edilemez
    readCSV('motherboard', ['name', 'socket', 'cpu_brand', 'ram_type', 'ram_slots', 'score']),
    readCSV('memory', ['name', 'type', 'modules', 'score']),
    readCSV('gpu', ['name', 'power', 'score']),
    readCSV('psu', ['name', 'watt'])
  ]);
  cpu.forEach(c => { c.supported_ram = c.supported_ram || SOCKET_RAM[c.socket] || null; });
  lists = { cpu: byName(cpu), mobo: byName(mobo), ram, gpu, psu: psu.sort((a, b) => a.watt - b.watt) };
}

// [anahtar, etiket, arama kutusu]
const fields = [
  ['cpu', 'İşlemci (CPU)', true],
  ['mobo', 'Anakart', true],
  ['ram', 'Bellek (RAM)', false],
  ['gpu', 'Ekran kartı (GPU)', true],
  ['psu', 'Güç kaynağı (PSU)', false]
];
const selected = {};
let resolution = '1080p';

const pick = key => lists[key][selected[key]];
const minPower = (cpu, gpu) => Math.ceil((cpu.power + gpu.power + 150) / 50) * 50;

// "Sadece uyumlu parçaları göster" filtresi: diğer seçimlerle çakışanları gizler
function fits(key, part) {
  if (!$('#only').checked) return true;
  const cpu = key === 'cpu' ? part : pick('cpu');
  const mobo = key === 'mobo' ? part : pick('mobo');
  const ram = key === 'ram' ? part : pick('ram');
  if (key === 'gpu') return true;
  if (key === 'psu') return !pick('cpu') || !pick('gpu') || part.watt >= minPower(pick('cpu'), pick('gpu'));
  if (cpu && mobo && (cpu.brand !== mobo.cpu_brand || cpu.socket !== mobo.socket)) return false;
  if (mobo && ram && (ram.type !== mobo.ram_type || ram.modules > mobo.ram_slots)) return false;
  return !(cpu && ram && !(cpu.supported_ram || '').split(',').includes(ram.type));
}

function refill() {
  for (const [key] of fields) fill(key, $('#' + key + '-q')?.value);
}

// Listelerde yalnızca ad görünür, puan yazılmaz
function fill(key, query = '') {
  const el = $('#' + key);
  const words = lower(query).split(' ');
  el.innerHTML = '';
  el.add(new Option('Seçiniz', ''));
  lists[key].forEach((part, i) => {
    if (words.every(w => lower(part.name).includes(w)) && fits(key, part)) el.add(new Option(part.name, i));
  });
  if (el.length === 1) el.options[0].text = 'Sonuç yok';
  el.value = [...el.options].some(o => o.value === selected[key]) ? selected[key] : '';
  selected[key] = el.value;
}

function build() {
  for (const [key, label, searchable] of fields) {
    selected[key] = '';
    const search = searchable ? `<input type="search" id="${key}-q" autocomplete="off" placeholder="Model ara" aria-label="${label} ara">` : '';
    $('#pick').insertAdjacentHTML('beforeend', `<div class="field"><label for="${key}">${label}</label>${search}<select id="${key}" autocomplete="off"></select></div>`);
  }
  // Paylaşılan link (#cpu=...&gpu=...) parçaları ada göre seçer
  const shared = new URLSearchParams(location.hash.slice(1));
  for (const [key] of fields) {
    const index = lists[key].findIndex(p => p.name === shared.get(key));
    if (index >= 0) selected[key] = String(index);
  }
  if (['1080p', '1440p', '4K'].includes(shared.get('res'))) resolution = shared.get('res');
  refill();
  for (const [key, , searchable] of fields) {
    $('#' + key).onchange = e => { selected[key] = e.target.value; refill(); draw(); };
    if (searchable) $('#' + key + '-q').oninput = e => { fill(key, e.target.value); draw(); };
  }
  $('#only').onchange = () => { refill(); draw(); };
}

async function copyLink(button) {
  const params = new URLSearchParams(fields.map(([key]) => [key, pick(key).name]));
  params.set('res', resolution);
  history.replaceState(null, '', '#' + params);
  try {
    await navigator.clipboard.writeText(location.href);
    button.textContent = '✔ Link kopyalandı';
  } catch {
    button.textContent = 'Linki adres çubuğundan kopyala';
  }
}

const icons = {
  cpu: '<rect x="7" y="7" width="10" height="10"/><path d="M10 3v4M14 3v4M10 17v4M14 17v4M3 10h4M3 14h4M17 10h4M17 14h4"/>',
  mobo: '<rect x="4" y="4" width="16" height="16"/><path d="M8 8h5v5H8zM16 8v8M8 16h5"/>',
  ram: '<path d="M3 8h18v8H3zM7 11v2M12 11v2M17 11v2"/>',
  gpu: '<path d="M3 7h18v10H3z"/><circle cx="9" cy="12" r="2"/><circle cx="16" cy="12" r="2"/>',
  psu: '<path d="M4 5h16v14H4z"/><circle cx="10" cy="12" r="3.5"/><path d="M16 9h1M16 12h1"/>'
};

function partCards() {
  return '<div class="cards">' + fields.map(([key, label]) => {
    const p = pick(key);
    if (!p) return '';
    const info = { cpu: `${p.socket} • ${p.power}W`, mobo: `${p.chipset || p.socket} • ${p.ram_type}`,
      ram: `${p.type} • ${p.modules} Modül`, gpu: `${p.vram}GB • ${p.power}W`, psu: `${p.watt}W` }[key];
    return `<div class="part" title="${esc(p.name)}"><svg viewBox="0 0 24 24" aria-hidden="true">${icons[key]}</svg><div><small>${label.split(' (')[0]}</small><b>${esc(p.name)}</b><small>${esc(info)}</small></div></div>`;
  }).join('') + '</div>';
}

for (const r of ['1080p', '1440p', '4K']) {
  const button = document.createElement('button');
  button.textContent = r === '1440p' ? '1440p (2K)' : r === '4K' ? '4K UHD' : r;
  button.dataset.res = r;
  button.onclick = () => { resolution = r; draw(); };
  $('#res').append(button, ' ');
}

const box = (type, title, text) => `<div class="box ${type}"><b class="h">${title}</b>${text}</div>`;

function compatibilityErrors(cpu, mobo, ram) {
  const errors = [];
  if (cpu.brand !== mobo.cpu_brand) errors.push(`İşlemci ${cpu.brand}, anakart ${mobo.cpu_brand} platformu için.`);
  if (cpu.socket !== mobo.socket) errors.push(`Soket uyuşmuyor: işlemci ${cpu.socket}, anakart ${mobo.socket}.`);
  if (ram.type !== mobo.ram_type) errors.push(`Anakart ${mobo.ram_type} istiyor, seçilen RAM ${ram.type}.`);
  if (ram.modules > mobo.ram_slots) errors.push(`RAM ${ram.modules} modül, anakartta ${mobo.ram_slots} slot var.`);
  const supported = (cpu.supported_ram || '').split(',').map(s => s.trim());
  if (!supported.includes(ram.type)) errors.push(`İşlemci ${ram.type} desteklemiyor (${supported.join(', ')}).`);
  return errors;
}

function systemScore(cpu, gpu, ram, mobo) {
  const raw = gpu.score * 0.45 + cpu.score * 0.35 + ram.score * 0.10 + mobo.score * 0.10;
  const penalty = Math.max(0, Math.abs(cpu.score - gpu.score) - 15) * 0.25;
  const total = Math.min(100, Math.max(1, Math.round(raw - penalty)));
  const grade = total >= 88 ? 'S - Üst Seviye' : total >= 72 ? 'A - Çok İyi'
    : total >= 55 ? 'B - Orta / Güzel' : total >= 40 ? 'C - Temel' : 'D - Giriş';
  return { raw, penalty, total, grade };
}

function bottleneck(cpu, gpu) {
  const [cpuFactor, gpuFactor] = { '1080p': [0.92, 1], '1440p': [1, 1], '4K': [1.08, 0.95] }[resolution];
  const c = cpu.score * cpuFactor;
  const g = gpu.score * gpuFactor;
  const percent = Math.round(Math.abs(c - g) / Math.max(c, g) * 100);
  const level = percent <= 10 ? 0 : percent <= 20 ? 1 : 2;
  return { percent, level, cpuLimited: c < g, source: c < g ? 'İşlemci (CPU)' : 'Ekran Kartı (GPU)' };
}

function draw() {
  document.querySelectorAll('[data-res]').forEach(b => b.setAttribute('aria-pressed', b.dataset.res === resolution));
  const [cpu, mobo, ram, gpu, psu] = fields.map(([key]) => pick(key));
  if (!cpu || !mobo || !ram || !gpu || !psu) {
    $('#out').innerHTML = box('warn', 'Parça seçimi eksik', 'Sonucu görmek için tüm parçaları seç.') + partCards();
    return;
  }

  const errors = compatibilityErrors(cpu, mobo, ram);
  if (errors.length) {
    $('#out').innerHTML = box('bad', '✖ Uyumlu Değildir!', errors.map(esc).join('<br>')) + partCards();
    return;
  }

  const b = bottleneck(cpu, gpu);
  const s = systemScore(cpu, gpu, ram, mobo);
  const minPsu = minPower(cpu, gpu);
  const psuWarning = psu.watt < minPsu - 100
    ? `<small class="psu">⚠ PSU yetersiz olabilir: ${psu.watt}W seçtin, önerilen ${minPsu}W.</small>` : '';
  const title = ['✔ Tüm Parçalar Uyumludur!',
    '✔ Tüm Parçalar Uyumludur, fakat hafif darboğaz vardır!',
    '✔ Tüm Parçalar Uyumludur, fakat belirgin darboğaz vardır!'][b.level];
  const reason = b.level ? `${b.source} kaynaklı %${b.percent} darboğaz oluşuyor` : 'parçalar dengeli çalışıyor';
  let html = box(b.level ? 'warn' : 'ok', title,
    `${resolution} çözünürlükte ${reason}. (Önerilen min. PSU: <b>${minPsu}W</b>)${psuWarning}`) + partCards();

  const bars = [['İşlemci (CPU)', cpu.score], ['Ekran Kartı (GPU)', gpu.score], ['Bellek (RAM)', ram.score], ['Anakart', mobo.score]]
    .map(([n, v]) => `<div class="row"><span>${n}</span><span>${v}/100</span></div><div class="bar"><i style="width:${Math.min(100, Math.max(0, v))}%"></i></div>`)
    .join('');
  const quality = s.total >= 88 ? 'Ultra ayarlarda yüksek FPS deneyimi' : s.total >= 72 ? 'Yüksek ayarlarda akıcı deneyim'
    : s.total >= 55 ? 'Orta-yüksek ayarlarda oynanabilir deneyim' : s.total >= 40 ? 'Düşük-orta ayarlarda deneyim' : 'Hafif ve eski oyunlar için uygun';
  html += `<div class="score"><div class="top"><div>100 üzerinden sistem puanı<br><span class="n">${s.total}</span> / 100</div><div class="actions"><span class="badge">${s.grade}</span><button type="button" id="copy">🔗 Linki Kopyala</button></div></div><div class="fps">🎮 <b>Beklenen Oyun Deneyimi:</b> ${resolution} ${quality}</div>${bars}</div>`;

  let detail = !b.level ? `%${b.percent} fark: işlemci ve ekran kartı birbirine uygun.`
    : b.cpuLimited ? `<b>${esc(cpu.name)}</b>, <b>${esc(gpu.name)}</b> kartını tam besleyemiyor. FPS'i işlemci sınırlar.`
      : `<b>${esc(gpu.name)}</b>, <b>${esc(cpu.name)}</b> işlemcisine göre zayıf kalıyor. FPS'i ekran kartı sınırlar.`;
  const average = (cpu.score + gpu.score) / 2;
  if (average < 50) detail += `<hr><b>Genel Güç Uyarısı:</b> Ortalama skor ${average.toFixed(1)} (&lt; 50). Modern oyunlarda düşük/orta ayarlar gerekebilir.`;
  const heading = ['✔ Darboğaz Yok', `⚠ Hafif Darboğaz (%${b.percent}, ${b.source})`,
    `✖ Belirgin Darboğaz Var! (%${b.percent}, ${b.source})`][b.level];
  $('#out').innerHTML = html + box(['ok', 'warn', 'bad'][b.level], heading, detail);
  $('#copy').onclick = e => copyLink(e.target);
}

loadData().then(() => { build(); draw(); }).catch(error => {
  const hint = location.protocol === 'file:'
    ? 'Dosyayı çift tıklayarak açtın; tarayıcı CSV okumaya izin vermez. GitHub Pages üzerinden ya da "python -m http.server" ile aç.'
    : esc(error.message);
  $('#out').innerHTML = box('bad', 'Veriler yüklenemedi', hint);
});
