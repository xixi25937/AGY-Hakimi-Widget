$ErrorActionPreference = 'Stop'

$Src = $PSScriptRoot
$Dst = Join-Path $env:USERPROFILE ".gemini\config\plugins\agy-gemini-widget"

# Stop existing widget cleanly if running
try {
    Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:19487/quit" -TimeoutSec 2 | Out-Null
    for ($i = 0; $i -lt 20; $i++) {
        Start-Sleep -Milliseconds 150
        try {
            Invoke-RestMethod -Method Get -Uri "http://127.0.0.1:19487/health" -TimeoutSec 1 | Out-Null
        } catch {
            break
        }
    }
    Start-Sleep -Milliseconds 250
} catch {}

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

# Copy files in place so directories held open by Antigravity's sidecar host are never deleted
function Copy-TreeInPlace([string]$FromDir, [string]$ToDir) {
    New-Item -ItemType Directory -Path $ToDir -Force | Out-Null
    Get-ChildItem -LiteralPath $FromDir -Recurse -File | ForEach-Object {
        $rel = $_.FullName.Substring($FromDir.Length).TrimStart('\', '/')
        if ($rel -match '(^|[\\/])__pycache__([\\/]|$)') { return }
        $target = Join-Path $ToDir $rel
        $parent = Split-Path -Parent $target
        if (-not (Test-Path -LiteralPath $parent)) {
            New-Item -ItemType Directory -Path $parent -Force | Out-Null
        }
        Copy-Item -LiteralPath $_.FullName -Destination $target -Force
    }
}

foreach ($item in $Items) {
    $srcPath = Join-Path $Src $item
    if (-not (Test-Path -LiteralPath $srcPath)) { continue }
    $dstPath = Join-Path $Dst $item
    if (Test-Path -LiteralPath $srcPath -PathType Container) {
        Copy-TreeInPlace -FromDir $srcPath -ToDir $dstPath
    } else {
        Copy-Item -LiteralPath $srcPath -Destination $dstPath -Force
    }
}

# Bind the installed sidecar.json to a pythonw.exe that actually has PySide6 + Pillow
$candPaths = New-Object System.Collections.Generic.List[string]
foreach ($cmd in (Get-Command pythonw -All -ErrorAction SilentlyContinue)) {
    if ($cmd.Source) { $candPaths.Add($cmd.Source) }
}
foreach ($entry in ($env:PATH -split ';')) {
    $e = $entry.Trim().Trim('"')
    if (-not $e) { continue }
    $candPaths.Add((Join-Path $e "pythonw.exe"))
    if ((Split-Path -Leaf $e) -ieq "Scripts") {
        $parent = Split-Path -Parent $e
        if ($parent) { $candPaths.Add((Join-Path $parent "pythonw.exe")) }
    }
}
if ($env:CONDA_PREFIX) {
    $candPaths.Add((Join-Path $env:CONDA_PREFIX "pythonw.exe"))
}
foreach ($sub in @("miniforge3", "mambaforge", "anaconda3", "miniconda3")) {
    $candPaths.Add((Join-Path $env:USERPROFILE "$sub\pythonw.exe"))
}

$seen = @{}
$bestPythonW = $null
foreach ($cand in $candPaths) {
    if (-not (Test-Path -LiteralPath $cand -PathType Leaf)) { continue }
    $full = [System.IO.Path]::GetFullPath($cand)
    $key = $full.ToLowerInvariant()
    if ($seen.ContainsKey($key)) { continue }
    $seen[$key] = $true

    $sibling = Join-Path (Split-Path -Parent $full) "python.exe"
    $ok = $false
    if (Test-Path -LiteralPath $sibling -PathType Leaf) {
        & $sibling -c "import PySide6, PIL" 2>$null
        $ok = ($LASTEXITCODE -eq 0)
    } else {
        $p = Start-Process -FilePath $full -ArgumentList "-c","import PySide6, PIL" -Wait -PassThru -WindowStyle Hidden
        $ok = ($p.ExitCode -eq 0)
    }
    if ($ok) {
        $bestPythonW = $full
        break
    }
}

$sidecarPath = Join-Path $Dst "sidecars\gemini-widget\sidecar.json"
if ($bestPythonW -and (Test-Path -LiteralPath $sidecarPath -PathType Leaf)) {
    $utf8NoBom = [System.Text.UTF8Encoding]::new($false)
    $sidecarObj = [System.IO.File]::ReadAllText($sidecarPath, $utf8NoBom) | ConvertFrom-Json
    $sidecarObj.command = $bestPythonW
    $jsonOut = $sidecarObj | ConvertTo-Json -Depth 6
    [System.IO.File]::WriteAllText($sidecarPath, $jsonOut, $utf8NoBom)
    Write-Host "   Sidecar Python 已绑定: $bestPythonW"
} else {
    Write-Warning "未找到包含 PySide6 + Pillow 的 pythonw.exe，sidecar.json 保留默认 pythonw"
}

Write-Host "✅ 已安装 AGY 哈基米猫娘挂件 到: $Dst"
Write-Host "   数据目录保留在: $env:USERPROFILE\.gemini\antigravity\agy-gemini-widget\"
