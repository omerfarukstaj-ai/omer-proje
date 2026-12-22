# Donanım fiyat karşılaştırma

Bu proje kişisel kullanım için Windows bilgisayarında yerel çalışacak şekilde hazırlanmıştır. Arayüz ve API yalnızca 127.0.0.1 adresine bağlanır; internette yayınlanmaz.

## Windows 11 hızlı kurulum

1. Python 3.11 veya üzerini kur (kurulumda Python PATH seçeneğini etkinleştir).
2. Depoyu bilgisayarına indir veya GitHub'dan ZIP olarak al.
3. Depo klasöründeki kurulum.bat dosyasına çift tıkla. Python paketleri ve Playwright Chromium yüklenir.
4. Açılan backend/.env dosyasında GEMINI_API_KEY alanına kendi Gemini anahtarını yazıp kaydet. Anahtarı kimseyle paylaşma.
5. baslat.bat dosyasına çift tıkla.
6. Arayüz: http://127.0.0.1:5500/fiyat-karsilastir.html
7. API sağlık kontrolü: http://127.0.0.1:8000/health

## Nasıl çalışır?

- FastAPI yerel bilgisayarda 127.0.0.1:8000 üzerinde çalışır.
- Ön yüz yerel olarak 127.0.0.1:5500 üzerinde sunulur.
- Playwright normal Chromium tarayıcısıyla mağazaların herkese açık sayfalarını açar; JavaScript ile yüklenen içerikleri okuyabilir.
- Gemini yalnızca arama terimlerini düzenler. Fiyat ve stok bilgisi mağaza sayfasındaki yapılandırılmış ürün verilerinden okunur.
- Fiyat geçmişi backend/data/prices.sqlite3 dosyasında saklanır. Tarayıcı profili backend/browser-profile altında tutulur.

## Mağaza erişimi

Yerel bağlantı, Render veri merkezi IP'sinden farklı olduğu için bazı 403 hatalarını ortadan kaldırabilir; garanti etmez. CAPTCHA, oturum açma, erişim engeli veya mağaza kullanım şartlarını aşmaya yönelik gizleme/bypass uygulanmaz. Mağaza erişimi reddederse doğrudan arama bağlantısı arayüzde gösterilir.

## Elle başlatma

PowerShell terminalinde backend klasörüne geçip .venv\\Scripts\\Activate.ps1 komutuyla sanal ortamı aç ve uvicorn main:app --host 127.0.0.1 --port 8000 komutunu çalıştır. Başka bir terminalde depo kök klasöründe python -m http.server 5500 --bind 127.0.0.1 komutunu çalıştır.

## Gizlilik

.env, SQLite veritabanı ve Playwright tarayıcı profili Git tarafından izlenmez. Gemini anahtarını asla HTML/JavaScript dosyasına veya GitHub'a koyma.
