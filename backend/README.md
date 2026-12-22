# Donanım fiyat karşılaştırma API'si

Bu servis, ön yüzdeki `fiyat-karsilastir.html` sayfasına arama API'si sağlar. Ürün keşfi için Brave Search API anahtarı gerekir. Bulunan mağaza sayfalarında JSON-LD / Schema.org Offer verisi aranır; sayfada makinece okunabilir fiyat yoksa fiyat uydurulmaz ve teklif gösterilmez.

## Desteklenen mağazalar

- incehesap.com
- gaming.gen.tr
- itopya.com
- vatanbilgisayar.com
- sinerji.gen.tr

Mağazaların sayfa yapısı, erişim kuralları ve kullanım şartları zamanla değişebilir. Bu ilk sürüm yalnızca herkese açık HTTPS ürün sayfalarını düşük sıklıkta okur. CAPTCHA, oturum açma veya erişim engellerini aşmaya çalışmaz.

## Yerelde çalıştırma

1. Python 3.11 veya üstünü kur.
2. Bu klasörde sanal ortam oluştur ve bağımlılıkları yükle:

   ```bash
   python -m venv .venv
   # Windows:
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```

3. `.env.example` dosyasını `.env` olarak kopyala ve Brave Search API anahtarını ekle.
4. Servisi başlat:

   ```bash
   uvicorn main:app --reload --port 8000
   ```

5. Tarayıcıda `http://localhost:8000/docs` adresini aç. Ön yüzü Live Server ile aç; gerekiyorsa `window.PRICE_API_BASE` değerini backend adresine ayarla.

## API

- `GET /health`
- `GET /api/search?q=RTX%205070` — beş mağazada arama yapar ve yapılandırılmış teklifleri döndürür.
- `POST /api/track` — izin verilen mağazalardan ürün URL'sini izlemeye ekler.
- `GET /api/history/{product_id}` — kaydedilmiş fiyat geçmişini döndürür.

## Sınırlamalar

- Her mağazanın resmi API / ürün feed erişimi ayrıca doğrulanmalıdır. Bu iskelet resmi mağaza API entegrasyonu iddiasında değildir.
- Mağaza sayfaları JSON-LD fiyatı sağlamıyorsa o sayfa için otomatik fiyat gösterilmez.
- Aynı ürünün farklı mağazalardaki varyantlarını eşleştirme henüz kesin değildir; sonuçlar ürün başlığı ve mağaza bağlantısıyla ayrı teklif olarak listelenir.
- Brave Search API anahtarı ve backend'i internete açık bir sunucuda barındırma gerekir. Anahtarı HTML/JavaScript içine koyma.
