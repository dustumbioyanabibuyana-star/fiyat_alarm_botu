@echo off
title Fiyat Alarm Botu - Durdurucu
echo Fiyat Alarm Botu ve yalnizca bot servisleri durduruluyor...
taskkill /F /FI "WINDOWTITLE eq Fiyat Alarm Botu*" >nul 2>nul
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.Name -match 'python(\.exe)?$' -and $_.CommandLine -match 'fiyat_alarm_botu' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
echo Bot durduruldu.
timeout /t 2 /nobreak >nul
