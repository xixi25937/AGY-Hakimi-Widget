---
name: agy-gemini-widget
description: Control the AGY 哈基米猫娘挂件 floating desktop widget and inspect today's Antigravity token/cost usage ledger via its localhost API (http://127.0.0.1:19487).
---

# AGY 哈基米猫娘挂件

Use this skill when the user asks to show, hide, toggle, refresh, send a quote to, or check today's usage from **AGY 哈基米猫娘挂件**.

## Localhost Control API (`http://127.0.0.1:19487`)

On Windows PowerShell:

- Check health: `Invoke-RestMethod http://127.0.0.1:19487/health`
- Query today's usage ledger: `Invoke-RestMethod http://127.0.0.1:19487/status`
- Show widget: `Invoke-RestMethod -Method Post http://127.0.0.1:19487/show`
- Hide widget: `Invoke-RestMethod -Method Post http://127.0.0.1:19487/hide`
- Toggle visibility: `Invoke-RestMethod -Method Post http://127.0.0.1:19487/toggle`
- Refresh data now: `Invoke-RestMethod -Method Post http://127.0.0.1:19487/refresh`
- Pop a random Gemini persona quote: `Invoke-RestMethod -Method Post http://127.0.0.1:19487/quote`
- Trigger Quota Burn Party mode (sparkles + burn tier bubble): `Invoke-RestMethod -Method Post http://127.0.0.1:19487/party`
- Switch mascot skin (`"pixel_mini"` | `"default"` | `"custom"`, omit body to toggle pixel mini): `Invoke-RestMethod -Method Post -ContentType 'application/json' -Body '{"preset":"pixel_mini"}' http://127.0.0.1:19487/mascot`
- Toggle autonomous patrol walking (`true` | `false`, omit body to toggle): `Invoke-RestMethod -Method Post -ContentType 'application/json' -Body '{"enabled":true}' http://127.0.0.1:19487/patrol`
- Play a pixel Hajimi animation state (`"idle"` | `"drag"` | `"move"` | `"turn"` | `"click_tsundere"` | `"click_happy"` | `"click_shy"` | `"listen"`): `Invoke-RestMethod -Method Post -ContentType 'application/json' -Body '{"state":"click_happy","duration":2.5}' http://127.0.0.1:19487/state`
- Stop widget: `Invoke-RestMethod -Method Post http://127.0.0.1:19487/quit`

If the widget is not running yet, launch it with:

```powershell
Start-Process pythonw -ArgumentList "$env:USERPROFILE\.gemini\config\plugins\agy-gemini-widget\widget\main.py"
```

## Persistent Data Directory

`%USERPROFILE%\.gemini\antigravity\agy-gemini-widget\` stores `config.json`, `ledger.json`, `cursors.json`, and `custom_quotes.json`.
