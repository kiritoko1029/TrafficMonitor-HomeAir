$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    $Files = 'HomeAir.dll', 'HomeAir.exe'
    foreach ($Name in $Files) {
        if (!(Test-Path -LiteralPath "build\$Name" -PathType Leaf)) { throw "Missing build\$Name" }
    }
    $null = New-Item -ItemType Directory -Path dist -Force
    & "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:winexe /platform:x64 /optimize+ /codepage:65001 /out:dist\HomeAir-Setup.exe /resource:build\HomeAir.dll,HomeAir.dll /resource:build\HomeAir.exe,HomeAir.exe Install.cs
    if ($LASTEXITCODE) { throw 'Installer build failed' }
    $Payload = @('build\HomeAir.dll', 'build\HomeAir.exe', '使用说明.txt', 'licenses', 'GPL.txt', 'TrafficMonitor-LICENSE.txt')
    Compress-Archive -LiteralPath $Payload -DestinationPath dist\HomeAir-Portable-x64.zip -Force
    $Installer = [Reflection.Assembly]::Load([IO.File]::ReadAllBytes((Resolve-Path 'dist\HomeAir-Setup.exe').Path))
    $Portable = [IO.Compression.ZipFile]::OpenRead((Resolve-Path 'dist\HomeAir-Portable-x64.zip').Path)
    try {
        foreach ($Name in $Files) {
            $Expected = (Get-FileHash -LiteralPath "build\$Name").Hash
            $Embedded = $Installer.GetManifestResourceStream($Name)
            $Zipped = $Portable.GetEntry($Name).Open()
            try {
                foreach ($Stream in $Embedded, $Zipped) {
                    if ((Get-FileHash -InputStream $Stream).Hash -ne $Expected) { throw "Payload mismatch: $Name" }
                }
            } finally {
                $Embedded.Dispose()
                $Zipped.Dispose()
            }
        }
    } finally {
        $Portable.Dispose()
    }
    $Artifacts = 'HomeAir-Setup.exe', 'HomeAir-Portable-x64.zip'
    $Artifacts | ForEach-Object { '{0}  {1}' -f (Get-FileHash -LiteralPath "dist\$_").Hash.ToLowerInvariant(), $_ } |
        Set-Content -LiteralPath dist\SHA256SUMS.txt -Encoding ascii
    Get-ChildItem -LiteralPath dist | Select-Object Name, Length
} finally {
    Pop-Location
}
