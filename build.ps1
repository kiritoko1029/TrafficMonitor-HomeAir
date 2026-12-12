param([string]$Python = 'python')
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$Python = (Get-Command $Python).Source
$Build = Join-Path $PSScriptRoot 'build'
New-Item -Type Directory -Path $Build -Force | Out-Null
$env:PYINSTALLER_CONFIG_DIR = Join-Path $Build 'pyinstaller-cache'
$Header = Join-Path $PSScriptRoot 'PluginInterface.h'
if ((Get-FileHash -LiteralPath $Header).Hash -ne '1760D2CDF15DA70A567BFF367E79E470A8EE6AB33084C19A0E61A50153958F9B') { throw 'Unexpected TrafficMonitor header' }
if (!(Get-Command cl.exe -ErrorAction SilentlyContinue)) {
    $FindVS = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
    $VS = & $FindVS -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
    & "$VS\Common7\Tools\Launch-VsDevShell.ps1" -Arch amd64 -HostArch amd64 -SkipAutomaticLocation
}
& cl.exe /nologo /utf-8 /LD /W3 /EHsc /std:c++17 /O2 /MT /Fobuild\HomeAir.obj HomeAir.cpp user32.lib /link /OUT:build\HomeAir.dll /IMPLIB:build\HomeAir.lib /MACHINE:X64
if ($LASTEXITCODE) { throw 'DLL build failed' }
& $Python -m PyInstaller --noconfirm --log-level WARN --onefile --noupx --windowed --icon NONE --exclude-module PIL --collect-binaries Crypto --collect-data tzdata --distpath build --specpath build --workpath build/temp HomeAir.py
if ($LASTEXITCODE) { throw 'Helper build failed' }
& (Join-Path $PSScriptRoot 'package.ps1')
