$ErrorActionPreference = 'Stop'

try {
    Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:19487/quit" -TimeoutSec 2 | Out-Null
    Start-Sleep -Milliseconds 300
} catch {}

$Dst = Join-Path $env:USERPROFILE ".gemini\config\plugins\agy-gemini-widget"
if (Test-Path $Dst) {
    Remove-Item -Path $Dst -Recurse -Force
    Write-Host "✅ 已移除插件目录: $Dst"
} else {
    Write-Host "ℹ️ 插件目录不存在: $Dst"
}
Write-Host "提示：账本与设置仍保留在 $env:USERPROFILE\.gemini\antigravity\agy-gemini-widget\（如需彻底清理可手动删除）。"
