' Starts GGUF to Ollama with no console/terminal window. Double-click this .
' The venv's own pythonw.exe is only a launcher that Windows Terminal gives a console to, so run the real interpreter
' (named in .venv\pyvenv.cfg) directly and point it at the venv's packages.
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
here = fso.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = here
home = ""
Set f = fso.OpenTextFile(here & "\.venv\pyvenv.cfg", 1)
Do Until f.AtEndOfStream
    ln = f.ReadLine
    If LCase(Left(ln, 4)) = "home" Then home = Trim(Mid(ln, InStr(ln, "=") + 1))
Loop
f.Close
py = home & "\pythonw.exe"
If Not fso.FileExists(py) Then py = here & "\.venv\Scripts\pythonw.exe"
code = "import sys,site,runpy;sys.path.insert(0,r'" & here & "');site.addsitedir(r'" & here & "\.venv\Lib\site-packages');runpy.run_path('app.py',run_name='__main__')"
sh.Run """" & py & """ -c """ & code & """", 1, False
