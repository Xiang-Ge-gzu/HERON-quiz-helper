param([switch]$SelfTest, [switch]$NoBrowser)

$ErrorActionPreference = 'Stop'
try {
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    chcp 65001 > $null
} catch { }

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

$candidates = New-Object System.Collections.Generic.List[string]
$bundled = Join-Path $env:USERPROFILE '.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe'
if (Test-Path $bundled) { $candidates.Add($bundled) }
$pyLauncher = Get-Command py -ErrorAction SilentlyContinue
if ($pyLauncher) { $candidates.Add($pyLauncher.Source) }
$pythonCmd = Get-Command python -ErrorAction SilentlyContinue
if ($pythonCmd) { $candidates.Add($pythonCmd.Source) }

$exe = $null
foreach ($candidate in $candidates) {
    if ($candidate -and (Test-Path $candidate)) {
        $exe = $candidate
        break
    }
}

if (-not $exe) {
    Write-Host ''
    Write-Host '没有找到 Python。请先安装 Python 3.9 或更高版本，再运行本文件。' -ForegroundColor Yellow
    Write-Host '下载地址：https://www.python.org/downloads/'
    Write-Host ''
    Read-Host '按回车退出'
    exit 1
}

if ($SelfTest) {
    & $exe server.py --selftest
    exit $LASTEXITCODE
}

Write-Host ''
Write-Host '  网页习题搜答案 · 本地服务' -ForegroundColor Cyan
Write-Host '  正在启动，请保持本窗口开着；关闭窗口即停止服务。' -ForegroundColor DarkGray
Write-Host ''

if ($NoBrowser) {
    & $exe server.py --no-browser
} else {
    & $exe server.py --open
}
$code = $LASTEXITCODE
if ($code -ne 0) {
    Write-Host ''
    Write-Host "服务异常退出（代码 $code）。" -ForegroundColor Yellow
    Read-Host '按回车关闭'
}
exit $code
