# 生成便携版 ZIP：dist/package/TranslationTool-<版本>-portable.zip
$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $PSScriptRoot
$dist = Join-Path $root 'dist'
$exe = Join-Path $dist 'TranslationTool.exe'

if (-not (Test-Path $exe)) {
    throw "未找到 $exe，请先运行 build.bat 或 PyInstaller。"
}

$version = (Get-Item $exe).VersionInfo.FileVersion
$outDir = Join-Path $dist 'package'
$stage = Join-Path $outDir "TranslationTool-$version-portable"
$zip = Join-Path $outDir "TranslationTool-$version-portable.zip"

New-Item -ItemType Directory -Path $outDir -Force | Out-Null
if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
New-Item -ItemType Directory -Path $stage | Out-Null

Copy-Item $exe $stage
Copy-Item (Join-Path $root 'config.example.json') $stage
Copy-Item (Join-Path $root 'README.md') $stage

if (Test-Path $zip) { Remove-Item $zip -Force }
Compress-Archive -Path (Join-Path $stage '*') -DestinationPath $zip -CompressionLevel Optimal
Remove-Item $stage -Recurse -Force

Write-Host "便携包已生成：$zip"
