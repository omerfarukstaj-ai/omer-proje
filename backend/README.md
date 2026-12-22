# Donanım fiyat karşılaştırma API'si

Bu servis, ön yüzdeki `fiyat-karsilastir.html` sayfasına arama API'si sağlar. Ürün keşfi için Brave Search API anahtarı gerekir. Bulunan mağaza sayfalarında JSON-LD / Schema.org Offer verisi aranır; sayfada makinece okunabilir fiyat yoksa fiyat uydurulmaz ve teklif gösterilmez.

## Desteklenen mağazalar

- incehesap.com
- gaming.gen.tr
- itopya.com
- vatanbilgisayar.com
- sinerji.gen.tr

Mağazaların sayfa yapısı, erişim kuralları ve kullanım şartları zamanla değişebilir. Bu ilk sürüm yalnızca herkese açık HTTPS ürün sayfalarını okur. CAPTCHA, oturum açma veya erişim engellerini aşmaya çalışmaz.

## Render ile dağıtım

Depo kök dizininde `render.yaml` hazırlandı.

1. [Render](https://render.com/) hesabına giriş yap ve GitHub hesabını bağla.
2. **New → Blueprint** seçeneğini aç ve `omerfarukstaj-ai/omer-proje` deposunu seç.
3. Render yapılandırmada `render.yaml` dosyasını algılamalı. Servis için `feature/automatic-price-comparison` dalını seçtiğini kontrol et.
4. `BRAVE_SEARCH_API_KEY` için Brave panelinden aldığın anahtarı Render ortam değişkeni olarak gir. Anahtarı GitHub'a, HTML'e veya bu sohbete koyma.
5. Blueprint'i uygula ve deploy tamamlanana kadar bekle.
6. Render'ın verdiği servis adresini açıp sonuna `/health` ekle. JSON içinde `"status":"ok"` görmelisin.
7. Ön yüzdeki `prices.js` dosyasının en üstündeki `API_BASE` değerini Render servis adresinle değiştir. Örnek: `https://ornek-servis.onrender.com`.
8. GitHub Pages kullanıyorsan ana sitenin adresini Render servisinin `CORS_ORIGINS` ortam değişkenine ekle. Birden fazla adres virgülle ayrılır.

Render ücretsiz web servisleri 15 dakika etkinlik olmazsa uykuya geçebilir; ilk istek yeniden açılma süresi nedeniyle gecikebilir. Ücretsiz servisin dosya sistemi geçicidir. Bu nedenle bu ilk sürümde SQLite fiyat geçmişi deploy/yeniden başlatma sonrasında kalıcı kabul edilmemelidir. Kalıcı fiyat geçmişi için yönetilen PostgreSQL veya kalıcı disk gerekir.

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

5. `http://localhost:8000/docs` adresinden API'yi test et. Ön yüzü Live Server ile aç.

## API

- `GET /health`
- `GET /api/search?q=RTX%205070` — beş mağazada arama yapar ve yapılandırılmış teklifleri döndürür.
- `POST /api/track` — izin verilen mağazalardan ürün URL'sini izlemeye ekler.
- `GET /api/history/{product_id}` — kaydedilmiş fiyat geçmişini döndürür.

## Sınırlamalar

- Bu proje resmi mağaza API entegrasyonu iddiasında değildir. İlk sürüm, herkese açık ürün sayfalarındaki makinece okunabilir JSON-LD verisini kullanır.
- Mağaza sayfaları fiyatı JSON-LD ile sunmuyorsa o sayfa için otomatik fiyat gösterilmez.
- Aynı ürünün farklı mağazalardaki varyantlarını eşleştirme henüz kesin değildir.
- Brave Search API anahtarı gereklidir. Anahtarı HTML/JavaScript içine koyma.
