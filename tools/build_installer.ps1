# 构建 Inno Setup 安装包：dist/installer/TranslationTool-Setup-<版本>.exe
param(
    [string]$Iscc = ''
)

$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $PSScriptRoot
$exe = Join-Path $root 'dist\TranslationTool.exe'
$iss = Join-Path $root 'installer\TranslationTool.iss'

if (-not (Test-Path $exe)) {
    throw "未找到 $exe，请先运行 build.bat 或 PyInstaller。"
}

if (-not $Iscc) {
    $candidates = @(
        (Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe'),
        (Join-Path $env:ProgramFiles 'Inno Setup 6\ISCC.exe'),
        (Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe')
    )
    $Iscc = $candidates | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
}

if (-not $Iscc) {
    throw '未找到 Inno Setup 6 的 ISCC.exe。请安装 Inno Setup 6，或用 -Iscc 指定路径。'
}

& $Iscc $iss
if ($LASTEXITCODE -ne 0) {
    throw "Inno Setup 编译失败，退出码 $LASTEXITCODE"
}

Write-Host "安装包已生成：$(Join-Path $root 'dist\installer')"
