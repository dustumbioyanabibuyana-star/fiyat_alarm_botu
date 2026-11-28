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
set "LEGACY_VBS_PATH=%STARTUP_DIR%\FiyatAlarmBotu_Sessiz.vbs"
set "SHORTCUT_PATH=%STARTUP_DIR%\FiyatAlarmBotu.lnk"

echo [*] Hedef Klasor: %STARTUP_DIR%

:: Eski kopyalanmis VBS varsa temizle, calisma dizinli kisayol olustur
if exist "%LEGACY_VBS_PATH%" del /f /q "%LEGACY_VBS_PATH%" >nul 2>nul
powershell -NoProfile -Command "$ws = New-Object -ComObject WScript.Shell; $sc = $ws.CreateShortcut('%SHORTCUT_PATH%'); $sc.TargetPath = '%VBS_PATH%'; $sc.WorkingDirectory = '%SCRIPT_DIR%'; $sc.Save()" >nul 2>nul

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
