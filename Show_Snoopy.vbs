Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
baseDir = fso.GetParentFolderName(WScript.ScriptFullName)
pythonw = baseDir & "\.venv\Scripts\pythonw.exe"
script = baseDir & "\main.py"
shell.Run Chr(34) & pythonw & Chr(34) & " " & Chr(34) & script & Chr(34) & " --toggle", 0, False
