# 以管理员身份运行：提取微信数据库密钥
# 用法：右键"以管理员身份运行 PowerShell"，然后  .\scan_key.ps1
#      或指定账号：  .\scan_key.ps1 -AccountDir "C:\Users\你\Documents\xwechat_files\wxid_xxx_abcd"

param(
    [string]$AccountDir = "",
    [string]$Python = ""
)

$ErrorActionPreference = 'Continue'
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $scriptDir

if (-not $Python) {
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) { $Python = $cmd.Source } else { $Python = "python" }
}

$IsAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
           ).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
Write-Host "管理员权限: $IsAdmin" -ForegroundColor Cyan
if (-not $IsAdmin) {
    Write-Host "!! 不是管理员，读取微信进程内存会失败。请右键『以管理员身份运行』。" -ForegroundColor Red
    Read-Host "按回车退出"
    exit 1
}

$env:PYTHONIOENCODING = 'utf-8'
$logDir = Join-Path (Split-Path -Parent $scriptDir) 'work'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir 'extract_key.log'

$argsList = @('-m', 'wxlog.extract_key')
if ($AccountDir) { $argsList += @('--account-dir', $AccountDir) }

& $Python @argsList 2>&1 | Tee-Object -FilePath $log
Write-Host ""
Write-Host "日志: $log" -ForegroundColor Cyan
if (Test-Path (Join-Path $logDir 'all_keys.json')) {
    Write-Host "成功：work\all_keys.json 已生成" -ForegroundColor Green
} else {
    Write-Host "没有生成密钥文件，请看上面的报错，或查阅 references\key-extraction.md" -ForegroundColor Yellow
}
Read-Host "按回车关闭"