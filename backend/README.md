# Donanım fiyat karşılaştırma API'si

Bu servis, ön yüzdeki `fiyat-karsilastir.html` sayfasına arama API'si sağlar. Ürün arama ifadelerini Gemini 3.5 Flash-Lite düzenler; ürün keşfi desteklenen mağazaların kendi arama sayfalarından yapılır. Bulunan ürün sayfalarında JSON-LD / Schema.org Offer verisi aranır. Sayfada makinece okunabilir fiyat yoksa fiyat uydurulmaz ve teklif gösterilmez.

## Desteklenen mağazalar

- incehesap.com
- gaming.gen.tr
- itopya.com
- vatanbilgisayar.com
- sinerji.gen.tr

Mağazaların arama URL'leri ve sayfa yapıları zamanla değişebilir. Bu ilk sürüm herkese açık HTTPS sayfalarını okur; CAPTCHA, oturum açma veya erişim engellerini aşmaya çalışmaz. Bazı mağazalar arama sonuçlarını JavaScript ile oluşturabilir veya bot trafiğini engelleyebilir; bu durumda o mağazadan otomatik sonuç alınamayabilir.

## Render ile dağıtım

Depo kök dizininde `render.yaml` hazırlandı.

1. [Render](https://render.com/) hesabına giriş yap ve GitHub hesabını bağla.
2. **New → Blueprint** seçeneğini aç ve `omerfarukstaj-ai/omer-proje` deposunu seç.
3. `feature/automatic-price-comparison` dalını seçtiğini kontrol et.
4. `GEMINI_API_KEY` için Google AI Studio'dan aldığın Gemini API anahtarını Render Environment bölümüne ekle. Anahtarı GitHub'a, HTML/JavaScript'e veya sohbete koyma.
5. `GEMINI_MODEL` varsayılan olarak `gemini-3.5-flash-lite` ayarlıdır. AI Studio'daki model kimliği farklı görünüyorsa burada onu kullan.
6. Blueprint'i uygula ve deploy tamamlanana kadar bekle.
7. Render servis adresinin sonuna `/health` ekle. JSON içinde `"status":"ok"` ve `"gemini_configured":true` görmelisin.
8. Ön yüzdeki `prices.js` dosyasının en üstündeki `API_BASE` değerini Render servis adresinle değiştir.
9. GitHub Pages kullanıyorsan ana sitenin adresini Render servisinin `CORS_ORIGINS` ortam değişkenine ekle. Birden fazla adres virgülle ayrılır.

Render ücretsiz web servisleri 15 dakika etkinlik olmazsa uykuya geçebilir; ilk istek yeniden açılma süresi nedeniyle gecikebilir. Ücretsiz servisin dosya sistemi geçicidir. Bu nedenle bu ilk sürümde SQLite fiyat geçmişi deploy/yeniden başlatma sonrasında kalıcı kabul edilmemelidir. Kalıcı fiyat geçmişi için yönetilen PostgreSQL veya kalıcı disk gerekir.

## Yerelde çalıştırma

1. Python 3.11 veya üstünü kur.
2. Bu klasörde sanal ortam oluştur ve bağımlılıkları yükle:

   ```bash
   python -m venv .venv
   # Windows:
   .venv\\Scripts\\activate
   pip install -r requirements.txt
   ```

3. `.env.example` dosyasını `.env` olarak kopyala ve `GEMINI_API_KEY` değerini ekle.
4. Servisi başlat:

   ```bash
   uvicorn main:app --reload --port 8000
   ```

5. `http://localhost:8000/docs` adresinden API'yi test et. Ön yüzü Live Server ile aç.

## API

- `GET /health`
- `GET /api/search?q=RTX%205070` — Gemini ile arama ifadesini düzenler, beş mağazanın kendi arama sayfalarını tarar ve JSON-LD fiyatlarını döndürür.
- `POST /api/track` — izin verilen mağazalardan ürün URL'sini izlemeye ekler.
- `GET /api/history/{product_id}` — kaydedilmiş fiyat geçmişini döndürür.

## Sınırlamalar

- Gemini arama motoru değildir; ürün adlarını normalize eder ve arama terimleri üretir. Google Search grounding kullanılmaz.
- Mağaza arama sayfaları değişebilir, JavaScript gerektirebilir veya bot erişimini engelleyebilir.
- Ürün fiyatı yalnızca herkese açık Schema.org JSON-LD verisi bulunduğunda gösterilir. HTML içindeki her fiyatın doğru ürün/varyantla eşleştiği garanti edilmez.
- Aynı ürünün farklı mağazalardaki varyantlarını eşleştirme henüz kesin değildir.
- Gemini ücretsiz katmanının istek/kullanım kotaları Google tarafından belirlenir ve değişebilir.
