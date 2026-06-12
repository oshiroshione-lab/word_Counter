' start_keycounter.vbs
' keycounter.py をコンソール窓なし(pythonw)で起動するランチャー。
' このファイルと keycounter.py は同じフォルダに置いてください。
' ダブルクリック、または Startup フォルダに置くとPC起動時に自動実行されます。

Set fso = CreateObject("Scripting.FileSystemObject")
Set sh  = CreateObject("WScript.Shell")

scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
target    = scriptDir & "\keycounter.py"

' pythonw（窓なしPython）で起動。0 = ウィンドウを表示しない
sh.Run "pythonw """ & target & """", 0, False
