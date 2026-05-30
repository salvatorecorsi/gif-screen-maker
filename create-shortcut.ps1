$base = $PSScriptRoot
$ws = New-Object -ComObject WScript.Shell
$desktop = $ws.SpecialFolders('Desktop')
$path = Join-Path $desktop 'GIF Screen Maker.lnk'
$lnk = $ws.CreateShortcut($path)
$lnk.TargetPath = Join-Path $base 'launch.vbs'
$lnk.WorkingDirectory = $base
$lnk.IconLocation = 'imageres.dll,166'
$lnk.Description = 'GIF Screen Maker'
$lnk.Save()
Write-Output "Creato: $path"
