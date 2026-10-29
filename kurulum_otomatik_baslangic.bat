@echo off
title Fiyat Alarm Botu - Otomatik Baslangic Kurulumu
echo ========================================================
echo   FIYAT ALARM BOTU - WINDOWS OTOMATIK BASLANGIC KURULUMU
echo ========================================================
echo.
echo Bu islem, bilgisayariniz her acildiginda botun sessizce
echo (ekranda siyah pencere olmadan) arka planda baslamasini saglar.
echo.

set "SCRIPT_DIR=%~dp0"
set "VBS_PATH=%SCRIPT_DIR%run_silent.vbs"
set "STARTUP_DIR=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
set "SHORTCUT_PATH=%STARTUP_DIR%\FiyatAlarmBotu_Sessiz.vbs"

echo [*] Hedef Klasor: %STARTUP_DIR%

:: Startup klasorune run_silent.vbs kopyala / bagla
copy /y "%VBS_PATH%" "%SHORTCUT_PATH%" >nul

if %errorlevel% equ 0 (
    echo.
    echo [BASARILI] Otomatik baslangic basariyla kuruldu!
    echo Bilgisayariniz her acildiginda bot arka planda calisacaktir.
    echo.
    echo Otomatik baslangici kaldirmak isterseniz su dosyayi silebilirsiniz:
    echo "%SHORTCUT_PATH%"
) else (
    echo.
    echo [HATA] Baslangic klasorune erisilemedi.
)

echo.
echo Cikmak icin herhangi bir tusa basin...
pause >nul
