@echo off
chcp 65001 >nul
powershell -NoProfile -Command "try { Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:19487/quit' -TimeoutSec 2 | Out-Null; Write-Host '已通知挂件退出。' } catch { Write-Host '挂件当前未在运行。' }"
