' Refresh only the task list for the Harness work panel, without network access.
' Runs every minute from the scheduled task "AI-Hub tasks".
' Writes storage/tasks.json so open and closed cards and pending ideas stay current between balance runs.
' Then writes storage/agents.json for the panel's Agents section (roles, skills, autotasks).
Dim shell, fso, hub, py, candidate, candidates, script, out, rc
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
hub = fso.GetParentFolderName(fso.GetParentFolderName(WScript.ScriptFullName))
candidates = Array( _
  "C:\Windows\py.exe", _
  shell.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\Programs\Python\Launcher\py.exe", _
  shell.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\Programs\Python\Python313\python.exe")
py = "py.exe"
For Each candidate In candidates
  If fso.FileExists(candidate) Then
    py = candidate
    Exit For
  End If
Next
script = hub & "\tools\balances.py"
out = hub & "\storage\tasks.json"
shell.CurrentDirectory = hub
' Wait for the task list before the agents build reads the same cards.
shell.Run """" & py & """ -3 -B """ & script & """ --tasks-only --out """ & out & """", 0, True
script = hub & "\tools\agents.py"
out = hub & "\storage\agents.json"
shell.Run """" & py & """ -3 -B """ & script & """ --out """ & out & """", 0, False

' Fallback signals when Harness is closed; fresh snapshots are skipped.
script = hub & "\tools\attention_snapshot.py"
rc = shell.Run("""" & py & """ -3 -B """ & script & """", 0, True)
If rc <> 0 Then WScript.Quit rc
