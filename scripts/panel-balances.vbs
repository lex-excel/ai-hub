' Refresh the standalone web panel data without a console window.
' Runs every 2 minutes from the scheduled task "AI-Hub balances".
' spend.py reads local session logs and writes storage/spend.json,
' balances.py fetches balances/limits and writes storage/balances.json,
' rates.py refreshes official CBR exchange rates by date (storage/rates-daily.json),
' economy.py turns balances/budget/subscriptions/spend into storage/economy.json
' (model availability reasons, top-up recommendations, warnings; rubles are
'  computed at the official rate of each expense day).
' projects.py turns cards, plans and spend.json into storage/projects.json
' (portfolio, queue, timeline; no network).
' No --since cutoff: since 11.12.2026 the owner asked to show the whole history
' (tasks and spend of the previous contour) in the panel, not just the 0.1.2 install.
' Paths are resolved from this script location, so the hub can move.
Dim shell, fso, hub, py, candidate, candidates, spend, balances, rates, economy, projects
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
spend = hub & "\tools\spend.py"
balances = hub & "\tools\balances.py"
rates = hub & "\tools\rates.py"
economy = hub & "\tools\economy.py"
projects = hub & "\tools\projects.py"
shell.CurrentDirectory = hub
shell.Run """" & py & """ -3 -B """ & spend & """ --out """ & hub & "\storage\spend.json""", 0, True
' Projects read spend.json, so they run after the spend build.
shell.Run """" & py & """ -3 -B """ & projects & """ --out """ & hub & "\storage\projects.json""", 0, True
' Balances must exist before economy: wait for them, then build storage/economy.json.
shell.Run """" & py & """ -3 -B """ & balances & """ --out """ & hub & "\storage\balances.json""", 0, True
' Official CBR rates per date: economy reads the cache, never the network.
shell.Run """" & py & """ -3 -B """ & rates, 0, True
shell.Run """" & py & """ -3 -B """ & economy & """ --out """ & hub & "\storage\economy.json""", 0, True
