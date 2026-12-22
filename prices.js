// Backend adresini dağıtım ortamında window.PRICE_API_BASE ile tanımlayabilirsin.
const API_BASE = (window.PRICE_API_BASE || "https://omer-proje.onrender.com").replace(/\/$/, "");
const form = document.querySelector("#search-form");
const queryInput = document.querySelector("#query");
const button = document.querySelector("#search-button");
const statusEl = document.querySelector("#status");
const resultsEl = document.querySelector("#results");
const money = value => new Intl.NumberFormat("tr-TR", {style:"currency",currency:"TRY",maximumFractionDigits:2}).format(value);

function renderStoreSearchLinks(diagnostics) {
  const entries = Object.values(diagnostics || {}).filter(item => item.search_url);
  if (!entries.length) return;
  const wrap = document.createElement("div");
  wrap.className = "store-search-fallback";
  const heading = document.createElement("p");
  heading.textContent = "Otomatik erişilemeyen mağazalarda aramayı doğrudan aç:";
  wrap.append(heading);
  for (const item of entries) {
    const link = document.createElement("a");
    link.href = item.search_url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = item.store + " mağazasında ara";
    wrap.append(link);
  }
  resultsEl.append(wrap);
}
const escapeHtml = value => String(value ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));

form.addEventListener("submit", async event => {
  event.preventDefault();
  const query = queryInput.value.trim();
  if (query.length < 2) return;
  button.disabled = true;
  button.textContent = "Aranıyor…";
  statusEl.textContent = "Mağazalar aranıyor; ürün sayfalarındaki fiyat ve stok bilgileri kontrol ediliyor.";
  resultsEl.replaceChildren();
  try {
    const response = await fetch(`${API_BASE}/api/search?q=${encodeURIComponent(query)}`);
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.detail || "Arama servisi hata verdi.");
    const offers = [...(payload.offers || [])].sort((a,b) => (a.price ?? Infinity) - (b.price ?? Infinity));
    const diagnostics = payload.store_diagnostics || {};
    renderStoreSearchLinks(diagnostics);
    const storeSummary = Object.values(diagnostics)
      .map(item => `${item.store}: ${item.status}${item.http_status ? ` (HTTP ${item.http_status})` : ""}`)
      .join(" · ");
    if (!offers.length) {
      statusEl.textContent = (payload.message || "Bu arama için okunabilir fiyat bulunamadı.")
        + (storeSummary ? ` Mağaza durumu: ${storeSummary}` : "");
      return;
    }
    const storeCounts = Object.entries(payload.store_results || {})
      .map(([store, count]) => `${store}: ${count}`)
      .join(" · ");
    statusEl.textContent = `${offers.length} teklif bulundu. ${storeCounts}. En düşük fiyat en üstte gösteriliyor.`
      + (storeSummary ? ` Arama durumu: ${storeSummary}` : "");
    const groups = new Map();
    for (const offer of offers) {
      const key = offer.product_name || query;
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(offer);
    }
    for (const [name, items] of groups) {
      const section = document.createElement("section");
      section.className = "result-group";
      section.innerHTML = `<h2>${escapeHtml(name)}</h2>` + items.map(item => `
        <article class="offer">
          <div><h3>${escapeHtml(item.store)}</h3><div class="store">${item.availability ? escapeHtml(item.availability) : "Stok bilgisi belirtilmemiş"} · ${item.currency || "TRY"}</div></div>
          <div class="price">${item.price == null ? "Fiyat yok" : money(item.price)}</div>
          <a href="${escapeHtml(item.url)}" target="_blank" rel="noopener noreferrer">Mağaza ürün sayfasını aç ↗</a>
        </article>`).join("");
      resultsEl.append(section);
    }
  } catch (error) {
    statusEl.textContent = `Bağlantı kurulamadı: ${error.message}. Backend servisini çalıştırıp API adresini kontrol et.`;
  } finally {
    button.disabled = false;
    button.textContent = "Fiyatları Ara";
  }
});
