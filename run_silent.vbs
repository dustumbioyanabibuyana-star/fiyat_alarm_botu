Set WshShell = CreateObject("WScript.Shell")
' 0 = Hide window, False = Do not wait for script to finish
WshShell.CurrentDirectory = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName)
WshShell.Run "cmd /c run_bot.bat", 0, False
Set WshShell = Nothing
