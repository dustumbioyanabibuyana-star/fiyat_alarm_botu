@echo off
title Fiyat Alarm Botu - Durdurucu
echo Fiyat Alarm Botu ve tum servisleri durduruluyor...
taskkill /F /FI "IMAGENAME eq python.exe" /FI "WINDOWTITLE eq Fiyat Alarm Botu*" 2>nul
taskkill /F /IM python.exe 2>nul
echo Bot durduruldu.
timeout /t 2 /nobreak >nul
