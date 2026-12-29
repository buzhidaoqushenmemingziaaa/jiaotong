<#
一键启动：真实后端（8017）+ 前端开发服务（5173），然后打开浏览器。

用法：双击 start.bat；或在 PowerShell 里运行 .\start.ps1
      .\start.ps1 -DryRun   只检查、只打印要做什么，不启动任何进程

前提（只需做一次，见 memory.md §3）：
  - 项目根目录下有 .venv（py -3.13 -m venv .venv，并装了引擎依赖）
  - ui\node_modules 已安装（cd ui; npm install）
#>
param(
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

$py = Join-Path $root '.venv\Scripts\python.exe'
$server = Join-Path $root '给C_接口包_v5_20261110gai00\04_后端服务\api_server.py'
$ui = Join-Path $root 'ui'
$backendPort = 8017
$frontendPort = 5173

function Test-Port([int]$port) {
    [bool](Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)
}

# ---------- 前提检查 ----------
$missing = @()
if (-not (Test-Path $py)) { $missing += '没有找到 .venv\Scripts\python.exe。先在项目根目录执行：py -3.13 -m venv .venv，再按 memory.md §3 装引擎依赖。' }
if (-not (Test-Path $server)) { $missing += "没有找到后端脚本：$server" }
if (-not (Test-Path (Join-Path $ui 'node_modules'))) { $missing += 'ui\node_modules 不存在。先执行：cd ui; npm install' }
if (-not (Get-Command npm -ErrorAction SilentlyContinue)) { $missing += '找不到 npm。请先安装 Node.js。' }
if ($missing.Count) {
    $missing | ForEach-Object { Write-Host "[错误] $_" -ForegroundColor Red }
    exit 1
}

# ---------- 后端 ----------
if (Test-Port $backendPort) {
    Write-Host "后端：端口 $backendPort 已有服务在监听，不重复启动。" -ForegroundColor Yellow
} elseif ($DryRun) {
    Write-Host "后端：将在新窗口启动 $server（端口 $backendPort）。"
} else {
    # 路径加引号，项目放在带空格的目录下也能启动
    Start-Process -FilePath $py -WorkingDirectory $root -ArgumentList @('-X', 'utf8', ('"{0}"' -f $server), '--port', "$backendPort")
    Write-Host "后端：已在新窗口启动（端口 $backendPort）。"
}

# ---------- 前端 ----------
if (Test-Port $frontendPort) {
    Write-Host "前端：端口 $frontendPort 已有服务在监听，不重复启动。" -ForegroundColor Yellow
} elseif ($DryRun) {
    Write-Host "前端：将在新窗口执行 npm run dev（端口 $frontendPort，/api 代理到 $backendPort）。"
} else {
    Start-Process -FilePath 'cmd.exe' -WorkingDirectory $ui -ArgumentList @('/k', 'npm run dev')
    Write-Host "前端：已在新窗口启动（端口 $frontendPort）。"
}

if ($DryRun) {
    Write-Host '检查完成，没有启动任何进程。' -ForegroundColor Green
    exit 0
}

# ---------- 打开浏览器 ----------
$url = "http://127.0.0.1:$frontendPort/"
$deadline = (Get-Date).AddSeconds(60)
while ((Get-Date) -lt $deadline) {
    try {
        $null = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 3
        Start-Process $url
        Write-Host "已打开浏览器：$url" -ForegroundColor Green
        exit 0
    } catch {
        Start-Sleep -Seconds 2
    }
}
Write-Host "[错误] 60 秒内前端没有响应，请看前一个窗口里 npm 的输出。" -ForegroundColor Red
exit 1
