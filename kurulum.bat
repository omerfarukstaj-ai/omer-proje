@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0backend"
echo [1/5] Python sanal ortami hazirlaniyor...
py -3.11 -m venv .venv
if errorlevel 1 goto error
echo [2/5] Python paketleri yukleniyor...
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto error
echo [3/5] Playwright Chromium tarayicisi yukleniyor...
.venv\Scripts\python.exe -m playwright install chromium
if errorlevel 1 goto error
echo [4/5] Yerel ayar dosyasi hazirlaniyor...
if not exist .env copy .env.example .env >nul
echo [5/5] .env dosyasi aciliyor. GEMINI_API_KEY alanina kendi anahtarini yaz.
notepad .env
echo.
echo Kurulum tamamlandi. Simdi baslat.bat dosyasini calistir.
pause
exit /b 0
:error
echo Kurulumda hata olustu. Python 3.11 ve internet baglantisini kontrol et.
pause
exit /b 1
