@echo off
chcp 65001 > nul
title Fiyat Alarm Botu - Vatan / MediaMarkt / Amazon / Teknosa / İncehesap / İtopya

echo ========================================================
echo         FIYAT ALARM BOTU - SUPERVISOR BASLATICI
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

:: 4. Supervisor ortam degiskeni (Python tarafindan anlasilmasi icin)
set BOT_SUPERVISED=1

echo [*] Fiyat Alarm Botu baslatiliyor...
echo [*] Kod veya ayar degisikliginde otomatik yeniden baslatilacaktir (Hot-Reload).
echo [*] Durdurmak icin pencereyi kapatabilir veya Ctrl + C tuslarina basabilirsiniz.
echo.

:loop
python main.py %*
set EXIT_CODE=%ERRORLEVEL%

if %EXIT_CODE% equ 42 (
    echo.
    echo ========================================================
    echo  [HOT-RELOAD] Kod veya yapilandirma degisikligi algilandi!
    echo  Bot ayni pencerede hemen yeniden baslatiliyor...
    echo ========================================================
    echo.
    goto loop
)

if %EXIT_CODE% equ 0 (
    echo.
    echo ========================================================
    echo Bot basariyla sonlandirildi.
    echo Pencereyi kapatmak icin herhangi bir tusa basin...
    echo ========================================================
    pause
    exit /b 0
)

:: Beklenmedik hata veya cokus durumu: Pencere ASLA kapanmasin, 5 saniye sonra oto-restart etsin
echo.
echo ========================================================
echo [UYARI] Bot beklenmedik bir sekilde sonlandi (Hata Kodu: %EXIT_CODE%).
echo 5 saniye icinde otomatik olarak yeniden baslatilacak...
echo (Durdurmak icin pencereyi kapatin veya Ctrl + C tuslarina basin)
echo ========================================================
timeout /t 5 /nobreak >nul
goto loop
