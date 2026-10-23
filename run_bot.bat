@echo off
chcp 65001 > nul
title Fiyat Alarm Botu - Vatan / MediaMarkt / Amazon / Teknosa / İncehesap

echo ========================================================
echo         FIYAT ALARM BOTU - BASLATICI
echo ========================================================
echo.

:: 1. Python kurulum kontrolu
where python >nul 2>nul
if %errorlevel% neq 0 (
    echo [HATA] Python bulunamadi! Lutfen Python yukleyin ve sistem PATH'ine ekleyin.
    echo.
    pause
    exit /b 1
)

:: 2. Calisma dizinini bu bat dosyasinin bulundugu klasor yap
cd /d "%~dp0"

:: 3. Yapilandirma dosyasi kontrolu
if not exist "config.yaml" (
    echo [UYARI] config.yaml bulunamadi!
)

:: 4. Botu calistir
echo [*] Fiyat Alarm Botu baslatiliyor...
echo [*] Durdurmak icin bu pencerede Ctrl + C tuslarina basabilirsiniz.
echo.

python main.py %*

echo.
echo ========================================================
echo Bot calismayi tamamladi veya sonlandirildi.
echo ========================================================
pause
