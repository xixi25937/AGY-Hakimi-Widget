$ErrorActionPreference = 'Stop'

$Src = $PSScriptRoot
$Dst = Join-Path $env:USERPROFILE ".gemini\config\plugins\agy-gemini-widget"

# Stop existing widget cleanly if running
try {
    Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:19487/quit" -TimeoutSec 2 | Out-Null
    Start-Sleep -Milliseconds 400
} catch {}

if (Test-Path $Dst) {
    Remove-Item -Path $Dst -Recurse -Force
}
New-Item -ItemType Directory -Path $Dst -Force | Out-Null

$Items = @(
    "plugin.json",
    "hooks.json",
    "README.md",
    "assets",
    "hooks",
    "sidecars",
    "skills",
    "widget",
    "启动挂件.bat",
    "停止挂件.bat"
)

foreach ($item in $Items) {
    $srcPath = Join-Path $Src $item
    if (Test-Path $srcPath) {
        Copy-Item -Path $srcPath -Destination $Dst -Recurse -Force
    }
}

Write-Host "✅ 已安装 AGY 哈基米猫娘挂件 到: $Dst"
Write-Host "   数据目录保留在: $env:USERPROFILE\.gemini\antigravity\agy-gemini-widget\"
