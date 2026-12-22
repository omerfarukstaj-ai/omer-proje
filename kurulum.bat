@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0backend"

set "PY_CMD="
where py >nul 2>nul
if not errorlevel 1 set "PY_CMD=py -3"
if not defined PY_CMD (
  where python >nul 2>nul
  if not errorlevel 1 set "PY_CMD=python"
)
if not defined PY_CMD goto python_missing

echo Python bulundu:
%PY_CMD% --version
if errorlevel 1 goto python_missing

echo [1/5] Python sanal ortami hazirlaniyor...
%PY_CMD% -m venv .venv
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
echo Kurulum tamamlandi. Simdi depo ana klasorundeki baslat.bat dosyasini calistir.
pause
exit /b 0

:python_missing
echo Python bulunamadi. Python 3.11 veya daha yeni bir surum kur.
echo Kurulumdan sonra yeni bir CMD penceresi acip tekrar dene.
echo Indirme: https://www.python.org/downloads/windows/
pause
exit /b 1

:error
echo Kurulumda hata olustu. Python 3.11+, internet baglantisi ve disk alanini kontrol et.
pause
exit /b 1
