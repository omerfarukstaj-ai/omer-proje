@echo off
chcp 65001 >nul
setlocal
if not exist "%~dp0backend\.venv\Scripts\python.exe" (
  echo Once kurulum.bat dosyasini calistir.
  pause
  exit /b 1
)
if not exist "%~dp0backend\.env" (
  echo backend\.env bulunamadi. Once kurulum.bat dosyasini calistir.
  pause
  exit /b 1
)
start "Omer Proje - API" cmd /k "cd /d ""%~dp0backend"" && .venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000"
timeout /t 2 /nobreak >nul
start "Omer Proje - Arayuz" cmd /k "cd /d ""%~dp0"" && backend\.venv\Scripts\python.exe -m http.server 5500 --bind 127.0.0.1"
timeout /t 2 /nobreak >nul
start "" "http://127.0.0.1:5500/fiyat-karsilastir.html"
echo Sistem yerel olarak baslatildi. Kapatmak icin acilan iki komut penceresini kapat.
