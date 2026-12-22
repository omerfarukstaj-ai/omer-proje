const $ = s => document.querySelector(s);
const lower = s => s.toLocaleLowerCase('en');
const byName = list => [...list].sort((a, b) => a.name.localeCompare(b.name));

const lists = {
  cpu: byName(dataset.cpu),
  // RAM tipi veya slot sayısı boş olan anakartlar test edilemez
  mobo: byName(dataset.motherboard.filter(m => m.ram_type && m.ram_slots)),
  ram: dataset.ram,
  gpu: dataset.gpu,
  psu: [...dataset.psu].sort((a, b) => a.watt - b.watt)
};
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

// Listelerde yalnızca ad görünür, puan yazılmaz
function fill(key, query = '') {
  const el = $('#' + key);
  const words = lower(query).split(' ');
  el.innerHTML = '';
  el.add(new Option('Seçiniz', ''));
  lists[key].forEach((part, i) => {
    if (words.every(w => lower(part.name).includes(w))) el.add(new Option(part.name, i));
  });
  if (el.length === 1) el.options[0].text = 'Sonuç yok';
  el.value = [...el.options].some(o => o.value === selected[key]) ? selected[key] : '';
  selected[key] = el.value;
}

for (const [key, label, searchable] of fields) {
  selected[key] = '';
  const search = searchable ? `<input type="search" autocomplete="off" placeholder="Model ara" aria-label="${label} ara">` : '';
  $('#pick').insertAdjacentHTML('beforeend', `<label>${label}${search}<select id="${key}" autocomplete="off" aria-label="${label}"></select></label>`);
  fill(key);
  const select = $('#' + key);
  select.onchange = () => { selected[key] = select.value; draw(); };
  if (searchable) {
    const input = select.previousElementSibling;
    input.oninput = () => { fill(key, input.value); draw(); };
  }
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
  const [cpu, mobo, ram, gpu, psu] = fields.map(([key]) => lists[key][selected[key]]);
  if (!cpu || !mobo || !ram || !gpu || !psu) {
    $('#out').innerHTML = box('warn', 'Parça seçimi eksik', 'Sonucu görmek için tüm parçaları seç.');
    return;
  }

  const errors = compatibilityErrors(cpu, mobo, ram);
  if (errors.length) {
    $('#out').innerHTML = box('bad', '✖ Uyumlu Değildir!', errors.join('<br>'));
    return;
  }

  const b = bottleneck(cpu, gpu);
  const s = systemScore(cpu, gpu, ram, mobo);
  const minPsu = Math.ceil((cpu.power + gpu.power + 150) / 50) * 50;
  const psuWarning = psu.watt < minPsu - 100
    ? `<small class="psu">⚠ PSU yetersiz olabilir: ${psu.watt}W seçtin, önerilen ${minPsu}W.</small>` : '';
  const title = ['✔ Tüm Parçalar Uyumludur!',
    '✔ Tüm Parçalar Uyumludur, fakat hafif darboğaz vardır!',
    '✔ Tüm Parçalar Uyumludur, fakat belirgin darboğaz vardır!'][b.level];
  const reason = b.level ? `${b.source} kaynaklı %${b.percent} darboğaz oluşuyor` : 'parçalar dengeli çalışıyor';
  let html = box(b.level ? 'warn' : 'ok', title,
    `${resolution} çözünürlükte ${reason}. (Önerilen min. PSU: <b>${minPsu}W</b>)${psuWarning}`);

const bars = [['İşlemci', cpu.score], ['Ekran Kartı', gpu.score],
  ['Bellek', ram.score], ['Anakart', mobo.score]]
  .map(([n, v]) => `<div class="row"><span>${n}</span><span>${v}/100</span></div><div class="bar"><i style="width:${v}%"></i></div>`)
  .join('');
html += `<div class="score"><div class="top"><div>100 üzerinden sistem puanı<br><span class="n">${s.total}</span> / 100</div><span class="badge">${s.grade}</span></div>${bars}</div>`;

  let detail = !b.level ? `%${b.percent} fark: işlemci ve ekran kartı birbirine uygun.`
    : b.cpuLimited ? `<b>${cpu.name}</b>, <b>${gpu.name}</b> kartını tam besleyemiyor. FPS'i işlemci sınırlar.`
      : `<b>${gpu.name}</b>, <b>${cpu.name}</b> işlemcisine göre zayıf kalıyor. FPS'i ekran kartı sınırlar.`;
  const average = (cpu.score + gpu.score) / 2;
  if (average < 50) detail += `<hr><b>Genel Güç Uyarısı:</b> Ortalama skor ${average.toFixed(1)} (&lt; 50). Modern oyunlarda düşük/orta ayarlar gerekebilir.`;
  const heading = ['✔ Darboğaz Yok', `⚠ Hafif Darboğaz (%${b.percent}, ${b.source})`,
    `✖ Belirgin Darboğaz Var! (%${b.percent}, ${b.source})`][b.level];
  $('#out').innerHTML = html + box(['ok', 'warn', 'bad'][b.level], heading, detail);
}

draw();
