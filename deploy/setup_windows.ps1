# Tailscale 一次性初始化（之后永不登录）
#
# 用法（Powerhell 管理员不必须，普通权限即可）：
#   .\setup_windows.ps1 -AuthKey tskey-auth-你的密钥
#
# 之后再重复：只有重装系统才需要重跑一次。

param(
    [Parameter(Mandatory = $true)]
    [string]$AuthKey,
    [string]$HostName = $env:COMPUTERNAME
)

$ErrorActionPreference = "Stop"

# 1. 安装 Tailscale（已安装则跳过）
$cli = "C:\Program Files\Tailscale\tailscale.exe"
if (-not (Test-Path $cli)) {
    Write-Host ">> 安装 Tailscale ..."
    winget install --id tailscale.tailscale -e --accept-package-agreements --accept-source-agreements
    if (-not (Test-Path $cli)) {
        # winget 装完 PATH 不一定刷新，找一下
        $found = Get-Command tailscale.exe -ErrorAction SilentlyContinue
        if ($found) { $cli = $found.Source }
        else { throw "安装后找不到 tailscale.exe，请重开一个终端再跑本脚本" }
    }
}

# 2. 用 Auth Key 注册设备（免浏览器、免登录界面）
Write-Host ">> 注册设备 [$HostName] ..."
& $cli up --authkey=$AuthKey --hostname=$HostName
if ($LASTEXITCODE -ne 0) { throw "tailscale up 失败，检查 Auth Key 是否有效" }

# 3. 报告状态
& $cli status

Write-Host ""
Write-Host ">> 完成！最后一步（一次性，网页上点一下）："
Write-Host "   打开 https://login.tailscale.com/admin/machines"
Write-Host "   找到 [$HostName] → 右侧 [...] → Disable key expiry"
Write-Host "   这样设备密钥永不过期，以后永远不用再登录。"
