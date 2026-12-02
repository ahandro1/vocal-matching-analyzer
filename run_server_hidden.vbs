' Helper used by start.bat: launches the uvicorn server with NO visible window,
' from the correct working directory. Not meant to be run on its own.
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = scriptDir
' 0 = hidden window, False = don't wait for it to exit.
sh.Run """" & scriptDir & "\.venv\Scripts\python.exe"" -m uvicorn app.main:app --port 8000", 0, False
