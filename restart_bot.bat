@echo off
title Fiyat Alarm Botu - Yeniden Baslatici
echo Bot yeniden baslatiliyor...
call stop_bot.bat
wscript.exe run_silent.vbs
echo Bot arka planda sessizce baslatildi!
echo Kontrol panelini acmak icin Kontrol_Paneli.bat dosyasina tiklayabilirsiniz.
timeout /t 3 /nobreak >nul
