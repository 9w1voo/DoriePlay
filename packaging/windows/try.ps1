# Installs dist\DoriePlay-windows.exe without questions, opens the installed program (demo) in its real window, takes a
# picture of the screen (dist\windows-window.png) and removes the program again. For GitHub's machine: build.yml.
$ErrorActionPreference = 'Stop'
$folder = "$env:LOCALAPPDATA\Programs\Dorie Play"
$quiet = '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART'
function Fail($text) { Write-Output "::error title=installed program::$text"; exit 1 }

$setup = Start-Process dist\DoriePlay-windows.exe -ArgumentList $quiet -Wait -PassThru
if ($setup.ExitCode -or -not (Test-Path "$folder\DoriePlay.exe")) { Fail "the installer ended with $($setup.ExitCode)" }
if (-not (Test-Path "$([Environment]::GetFolderPath('Programs'))\Dorie Play.lnk")) { Fail 'no Start menu entry' }

$program = Start-Process "$folder\DoriePlay.exe" -ArgumentList '--demo' -PassThru
foreach ($second in 1..60) { Start-Sleep 1; $program.Refresh(); if ($program.HasExited -or $program.MainWindowTitle) { break } }
Start-Sleep 10   # the page draws itself
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
$screen = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
$picture = New-Object System.Drawing.Bitmap $screen.Width, $screen.Height
[System.Drawing.Graphics]::FromImage($picture).CopyFromScreen($screen.Location, [System.Drawing.Point]::Empty, $screen.Size)
$picture.Save("$PWD\dist\windows-window.png")
$log = "$env:APPDATA\Dorie Play\startup.log"
if (Test-Path $log) { Fail ((Get-Content $log -Tail 5) -join ' | ') }
$program.Refresh()
if ($program.HasExited) { Fail 'the program closed by itself' }
if ($program.MainWindowTitle -ne 'Dorie Play') { Fail "no window; title: '$($program.MainWindowTitle)'" }
if (-not (Get-Process msedgewebview2 -ErrorAction SilentlyContinue)) { Fail 'the window has no page (WebView2 is not running)' }
Stop-Process $program -Force
Start-Sleep 3

Start-Process "$folder\unins000.exe" -ArgumentList $quiet -Wait
foreach ($second in 1..20) { if (-not (Test-Path "$folder\DoriePlay.exe")) { break }; Start-Sleep 1 }   # the remover finishes from a copy of itself
if (Test-Path "$folder\DoriePlay.exe") { Fail 'the program is still there after removal' }
Write-Output 'installed program ok'
