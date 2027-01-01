#!/usr/bin/env pwsh
<#
.SYNOPSIS
  Shared Windows x86_64 Desktop build, packaging, PE validation, and D3D12 WARP smoke gate.
  Used by both .github/workflows/ci.yml and .github/workflows/release.yml.

.EXAMPLE
  pwsh -NoProfile -File scripts/package_windows_desktop.ps1 -OutDir build/desktop -SmokeOutDir vrt-out/windows-desktop
#>
param(
  [string]$OutDir = "build/desktop",
  [string]$SmokeOutDir = ""
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $true

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $RepoRoot

function Resolve-FullPath([string]$PathValue) {
  if ([System.IO.Path]::IsPathRooted($PathValue)) {
    return $PathValue
  }
  return [System.IO.Path]::GetFullPath((Join-Path $RepoRoot $PathValue))
}

function Assert-ValidWindowsGuiPe([string]$ExePath) {
  if (-not (Test-Path -LiteralPath $ExePath -PathType Leaf)) {
    throw "FAIL: expected executable not found at $ExePath"
  }
  $bytes = [System.IO.File]::ReadAllBytes($ExePath)
  if ($bytes.Length -lt 0x100) {
    throw "FAIL: $ExePath is too small ($($bytes.Length) bytes) to be a valid PE binary"
  }
  if ($bytes[0] -ne 0x4D -or $bytes[1] -ne 0x5A) {
    throw "FAIL: $ExePath missing MZ DOS header signature"
  }
  $peOffset = [System.BitConverter]::ToUInt32($bytes, 0x3C)
  if ($peOffset + 24 + 70 -gt $bytes.Length) {
    throw "FAIL: $ExePath PE header offset ($peOffset) is out of bounds"
  }
  if ($bytes[$peOffset] -ne 0x50 -or $bytes[$peOffset + 1] -ne 0x45 -or $bytes[$peOffset + 2] -ne 0x00 -or $bytes[$peOffset + 3] -ne 0x00) {
    throw "FAIL: $ExePath missing PE\0\0 signature at offset $peOffset"
  }
  $machine = [System.BitConverter]::ToUInt16($bytes, $peOffset + 4)
  if ($machine -ne 0x8664) {
    throw ("FAIL: {0} PE machine is 0x{1:X4}, expected 0x8664 (x86-64)" -f $ExePath, $machine)
  }
  $optMagic = [System.BitConverter]::ToUInt16($bytes, $peOffset + 24)
  if ($optMagic -ne 0x020B) {
    throw ("FAIL: {0} optional header magic is 0x{1:X4}, expected 0x020B (PE32+)" -f $ExePath, $optMagic)
  }
  $subsystem = [System.BitConverter]::ToUInt16($bytes, $peOffset + 24 + 68)
  if ($subsystem -ne 2) {
    throw "FAIL: $ExePath PE subsystem is $subsystem, expected 2 (IMAGE_SUBSYSTEM_WINDOWS_GUI)"
  }

  $verInfo = [System.Diagnostics.FileVersionInfo]::GetVersionInfo($ExePath)
  if ([string]::IsNullOrWhiteSpace($verInfo.ProductName) -or ($verInfo.ProductName -notmatch "JChess")) {
    throw "FAIL: $ExePath FileVersionInfo.ProductName missing or unexpected ('$($verInfo.ProductName)')"
  }
  if ([string]::IsNullOrWhiteSpace($verInfo.FileDescription)) {
    throw "FAIL: $ExePath FileVersionInfo.FileDescription is empty"
  }
  Write-Host ("OK: verified PE32+ x86-64 GUI binary (subsystem=2, ProductName='{0}', Description='{1}', {2} bytes)" -f $verInfo.ProductName, $verInfo.FileDescription, $bytes.Length)
}

function Assert-ValidPng([string]$PngPath) {
  if (-not (Test-Path -LiteralPath $PngPath -PathType Leaf)) {
    throw "FAIL: expected rendered PNG not found at $PngPath"
  }
  $data = [System.IO.File]::ReadAllBytes($PngPath)
  if ($data.Length -lt 10000) {
    throw "FAIL: rendered PNG too small ($($data.Length) bytes): $PngPath"
  }
  $sig = [byte[]]@(0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A)
  for ($i = 0; $i -lt 8; $i++) {
    if ($data[$i] -ne $sig[$i]) {
      throw "FAIL: $PngPath does not start with valid PNG signature"
    }
  }
  $ihdrLen = ([uint32]$data[8] -shl 24) -bor ([uint32]$data[9] -shl 16) -bor ([uint32]$data[10] -shl 8) -bor [uint32]$data[11]
  $ihdrTag = [System.Text.Encoding]::ASCII.GetString($data, 12, 4)
  if ($ihdrTag -ne "IHDR" -or $ihdrLen -ne 13) {
    throw "FAIL: $PngPath missing valid IHDR chunk (tag='$ihdrTag', len=$ihdrLen)"
  }
  $width = ([uint32]$data[16] -shl 24) -bor ([uint32]$data[17] -shl 16) -bor ([uint32]$data[18] -shl 8) -bor [uint32]$data[19]
  $height = ([uint32]$data[20] -shl 24) -bor ([uint32]$data[21] -shl 16) -bor ([uint32]$data[22] -shl 8) -bor [uint32]$data[23]
  if ($width -lt 640 -or $height -lt 480) {
    throw "FAIL: rendered PNG dimensions too small (${width}x${height}): $PngPath"
  }
  Write-Host ("OK: rendered real D3D12 WARP frame ({0}x{1}, {2} bytes PNG)" -f $width, $height, $data.Length)
}

function Invoke-GuiExeWithEnv {
  param(
    [string]$ExePath,
    [string[]]$Arguments,
    [string]$WorkingDirectory,
    [hashtable]$EnvOverrides,
    [string[]]$EnvRemove = @(),
    [string]$StdOutPath,
    [string]$StdErrPath,
    [int]$TimeoutSeconds = 90
  )
  $psi = [System.Diagnostics.ProcessStartInfo]::new()
  $psi.FileName = $ExePath
  $psi.WorkingDirectory = $WorkingDirectory
  $psi.UseShellExecute = $false
  $psi.RedirectStandardOutput = $true
  $psi.RedirectStandardError = $true
  foreach ($arg in $Arguments) {
    [void]$psi.ArgumentList.Add($arg)
  }
  foreach ($rm in $EnvRemove) {
    [void]$psi.Environment.Remove($rm)
  }
  foreach ($k in $EnvOverrides.Keys) {
    $psi.Environment[$k] = [string]$EnvOverrides[$k]
  }

  $proc = [System.Diagnostics.Process]::new()
  $proc.StartInfo = $psi
  [void]$proc.Start()
  $outTask = $proc.StandardOutput.ReadToEndAsync()
  $errTask = $proc.StandardError.ReadToEndAsync()
  $exited = $proc.WaitForExit($TimeoutSeconds * 1000)
  if (-not $exited) {
    try { $proc.Kill($true) } catch {}
    throw "FAIL: $ExePath timed out after ${TimeoutSeconds}s"
  }
  $proc.WaitForExit()
  $stdoutText = $outTask.GetAwaiter().GetResult()
  $stderrText = $errTask.GetAwaiter().GetResult()
  [System.IO.File]::WriteAllText($StdOutPath, $stdoutText, [System.Text.UTF8Encoding]::new($false))
  [System.IO.File]::WriteAllText($StdErrPath, $stderrText, [System.Text.UTF8Encoding]::new($false))
  return $proc.ExitCode
}

$OutDirAbs = Resolve-FullPath $OutDir
New-Item -ItemType Directory -Force -Path $OutDirAbs | Out-Null

$WorkDir = Join-Path ([System.IO.Path]::GetTempPath()) ("jchess-win-pkg-" + [Guid]::NewGuid().ToString("N"))
$StageDir = Join-Path $WorkDir "pkg-windows"
$VerifyDir = Join-Path $WorkDir "JChess Preview Unpack"
$OtherCwd = Join-Path $WorkDir "other-cwd"
$IsolatedData = Join-Path $WorkDir "isolated-localappdata"

try {
  New-Item -ItemType Directory -Force -Path (Join-Path $StageDir "scripts") | Out-Null
  New-Item -ItemType Directory -Force -Path $OtherCwd | Out-Null
  New-Item -ItemType Directory -Force -Path $IsolatedData | Out-Null

  Write-Host "=== 1. Build pkg/app_desktop (Windows x86-64, BLOOD_CPU=x86-64) ==="
  $prevBloodCpu = $env:BLOOD_CPU
  $env:BLOOD_CPU = "x86-64"
  try {
    & blood build pkg/app_desktop/ -o (Join-Path $StageDir "jchess.exe")
    if ($LASTEXITCODE -ne 0) {
      throw "FAIL: blood build pkg/app_desktop/ exited with status $LASTEXITCODE"
    }
  } finally {
    if ($null -eq $prevBloodCpu) {
      Remove-Item Env:BLOOD_CPU -ErrorAction SilentlyContinue
    } else {
      $env:BLOOD_CPU = $prevBloodCpu
    }
  }

  $StagedExe = Join-Path $StageDir "jchess.exe"
  Write-Host "=== 2. Validate PE32+ x86-64 GUI subsystem & FileVersionInfo ==="
  Assert-ValidWindowsGuiPe $StagedExe

  Write-Host "=== 3. Stage portable archive (jchess.exe + assets + helper + notices + README-WINDOWS.txt) ==="
  Copy-Item -Path (Join-Path $RepoRoot "assets") -Destination (Join-Path $StageDir "assets") -Recurse -Force
  if (-not [string]::IsNullOrWhiteSpace($env:JCHESS_SENTRY_DSN)) {
    [System.IO.File]::WriteAllText(
      (Join-Path $StageDir "assets\sentry_dsn.txt"),
      ($env:JCHESS_SENTRY_DSN.Trim() + "`n"),
      [System.Text.UTF8Encoding]::new($false)
    )
  }
  Copy-Item -LiteralPath (Join-Path $RepoRoot "scripts\desktop_host_helper.py") -Destination (Join-Path $StageDir "scripts\desktop_host_helper.py") -Force
  Copy-Item -LiteralPath (Join-Path $RepoRoot "LICENSE") -Destination (Join-Path $StageDir "LICENSE") -Force
  Copy-Item -LiteralPath (Join-Path $RepoRoot "THIRD_PARTY_NOTICES.md") -Destination (Join-Path $StageDir "THIRD_PARTY_NOTICES.md") -Force

  $ReadmeWindows = @"
JChess for Windows (x86-64 Preview - Portable ZIP)
==================================================

Quick Start
-----------
1. Extract this entire archive to a folder you own (for example, C:\Tools\JChess\).
   Keep jchess.exe alongside the assets\ and scripts\ folders.
2. Double-click jchess.exe to launch.
3. Because this preview build is currently unsigned, Microsoft Defender SmartScreen
   may show "Windows protected your PC". Verify the SHA-256 checksum against
   SHA256SUMS.txt from GitHub Releases, then click "More info" -> "Run anyway".

Data & Settings
---------------
- Your saved games, repertoire, and preferences are stored in:
    %LOCALAPPDATA%\jchess\jchess_state.db
- Exported PGN, PNG, and GIF files default to %USERPROFILE%\Downloads.

Local Chess Engines (BYO Stockfish .exe)
----------------------------------------
- Core offline study, Pass & Play, SQLite storage, and native clipboard copy/paste
  require zero external dependencies.
- To enable local analysis and computer opponents, download Stockfish (or another
  UCI engine .exe) and either place it in an engines\ folder next to jchess.exe,
  add it to PATH, or register it in Settings -> Engines.

Optional Python 3.11+ Features
------------------------------
- Online Lichess Explorer / OAuth sign-in, Chess.com public archives, sound effects,
  and the native Browse .exe file picker use scripts\desktop_host_helper.py with
  Python 3.11+ on PATH (or JCHESS_PYTHON_PATH).
- Optional Maia-2 human move predictions additionally require numpy and onnxruntime.

Known Limitations (Windows Preview)
-----------------------------------
- Nearby Match (Bluetooth Low Energy) is not yet available on Windows.
- This preview is verified in CI on Direct3D 12 WARP; please report hardware GPU
  or HiDPI issues at https://github.com/JingYongLee/jchess/issues.
"@
  [System.IO.File]::WriteAllText(
    (Join-Path $StageDir "README-WINDOWS.txt"),
    $ReadmeWindows.Replace("`r`n", "`n").Replace("`n", "`r`n"),
    [System.Text.UTF8Encoding]::new($false)
  )

  # Enforce zero build/cache artifacts (.pdb, .obj, __pycache__)
  $forbidden = Get-ChildItem -Path $StageDir -Recurse -Force | Where-Object {
    ($_.PSIsContainer -and $_.Name -eq "__pycache__") -or
    (-not $_.PSIsContainer -and ($_.Extension -in @(".pdb", ".obj", ".pyc")))
  }
  if ($forbidden) {
    $names = ($forbidden | ForEach-Object { $_.FullName }) -join ", "
    throw "FAIL: staged Windows package contains forbidden build/cache artifacts: $names"
  }

  $ZipName = "jchess-windows-x86_64.zip"
  $ZipPath = Join-Path $OutDirAbs $ZipName
  $ShaPath = Join-Path $OutDirAbs "$ZipName.sha256"
  if (Test-Path -LiteralPath $ZipPath) {
    Remove-Item -LiteralPath $ZipPath -Force
  }
  Compress-Archive -Path (Join-Path $StageDir "*") -DestinationPath $ZipPath -CompressionLevel Optimal
  $zipHash = (Get-FileHash -Algorithm SHA256 -Path $ZipPath).Hash.ToLowerInvariant()
  $shaLine = "$zipHash  $ZipName`n"
  [System.IO.File]::WriteAllText($ShaPath, $shaLine, [System.Text.UTF8Encoding]::new($false))
  Write-Host "OK: packaged $ZipPath ($((Get-Item -LiteralPath $ZipPath).Length) bytes, sha256=$zipHash)"

  # Remove staging dir before unpacking so smoke check cannot resolve from it
  Remove-Item -LiteralPath $StageDir -Recurse -Force

  Write-Host "=== 4. Unpack portable ZIP into path with spaces & verify D3D12 WARP headless render ==="
  New-Item -ItemType Directory -Force -Path $VerifyDir | Out-Null
  Expand-Archive -Path $ZipPath -DestinationPath $VerifyDir -Force

  $UnpackedExe = Join-Path $VerifyDir "jchess.exe"
  $UnpackedAssets = Join-Path $VerifyDir "assets"
  $UnpackedOpenings = Join-Path $VerifyDir "assets\openings\names.tsv"
  $UnpackedHelper = Join-Path $VerifyDir "scripts\desktop_host_helper.py"
  foreach ($req in @($UnpackedExe, $UnpackedOpenings, $UnpackedHelper, (Join-Path $VerifyDir "LICENSE"), (Join-Path $VerifyDir "THIRD_PARTY_NOTICES.md"), (Join-Path $VerifyDir "README-WINDOWS.txt"))) {
    if (-not (Test-Path -LiteralPath $req -PathType Leaf)) {
      throw "FAIL: unpacked Windows archive missing required file: $req"
    }
  }
  Assert-ValidWindowsGuiPe $UnpackedExe

  $SmokePng = Join-Path $VerifyDir "smoke.png"
  $SmokeOutLog = Join-Path $WorkDir "smoke_stdout.log"
  $SmokeErrLog = Join-Path $WorkDir "smoke_stderr.log"
  # Run without JCHESS_ASSETS_DIR / JCHESS_OPENINGS_PATH / JCHESS_DB_PATH overrides from a different CWD
  # to prove default exe-anchored asset/opening discovery and %LOCALAPPDATA%\jchess\jchess_state.db creation.
  $smokeEnv = @{
    "BLOOD_UI_FORCE_WARP" = "1"
    "LOCALAPPDATA"        = $IsolatedData
    "JCHESS_ENGINE_PATH"  = ""
  }
  $smokeRc = Invoke-GuiExeWithEnv `
    -ExePath $UnpackedExe `
    -Arguments @("--headless-render", $SmokePng, "--frames", "3") `
    -WorkingDirectory $OtherCwd `
    -EnvOverrides $smokeEnv `
    -EnvRemove @("JCHESS_ASSETS_DIR", "JCHESS_OPENINGS_PATH", "JCHESS_DB_PATH", "JCHESS_HELPER_PATH") `
    -StdOutPath $SmokeOutLog `
    -StdErrPath $SmokeErrLog `
    -TimeoutSeconds 90

  if ($smokeRc -ne 0) {
    Write-Host "--- smoke stdout ---"
    Get-Content -LiteralPath $SmokeOutLog -ErrorAction SilentlyContinue
    Write-Host "--- smoke stderr ---"
    Get-Content -LiteralPath $SmokeErrLog -ErrorAction SilentlyContinue
    throw "FAIL: unpacked jchess.exe --headless-render exited with status $smokeRc"
  }
  Assert-ValidPng $SmokePng

  $ExpectedDefaultDb = Join-Path $IsolatedData "jchess\jchess_state.db"
  if (-not (Test-Path -LiteralPath $ExpectedDefaultDb -PathType Leaf)) {
    throw "FAIL: default resource discovery did not create %LOCALAPPDATA%\jchess\jchess_state.db at $ExpectedDefaultDb"
  }
  $defaultDbSize = (Get-Item -LiteralPath $ExpectedDefaultDb).Length
  if ($defaultDbSize -le 0) {
    throw "FAIL: default database $ExpectedDefaultDb is empty ($defaultDbSize bytes)"
  }
  Write-Host ("OK: verified default exe-anchored resources & SQLite creation at {0} ({1} bytes)" -f $ExpectedDefaultDb, $defaultDbSize)

  if (-not [string]::IsNullOrWhiteSpace($SmokeOutDir)) {
    $SmokeOutAbs = Resolve-FullPath $SmokeOutDir
    New-Item -ItemType Directory -Force -Path $SmokeOutAbs | Out-Null
    Copy-Item -LiteralPath $SmokePng -Destination (Join-Path $SmokeOutAbs "smoke.png") -Force
  }

  Write-Host "=== 5. Interactive E2E smoke test on unpacked binary (different CWD, WARP, invariants=fail) ==="
  $E2eOutLog = Join-Path $WorkDir "e2e_stdout.log"
  $E2eErrLog = Join-Path $WorkDir "e2e_stderr.log"
  $e2eEnv = @{
    "BLOOD_UI_FORCE_WARP"   = "1"
    "LOCALAPPDATA"          = $IsolatedData
    "JCHESS_E2E_SMOKE"      = "1"
    "JCHESS_DEV_INVARIANTS" = "fail"
    "JCHESS_ASSETS_DIR"     = $UnpackedAssets
    "JCHESS_OPENINGS_PATH"  = $UnpackedOpenings
    "JCHESS_DB_PATH"        = (Join-Path $VerifyDir "e2e_smoke.db")
    "JCHESS_ENGINE_PATH"    = ""
  }
  $e2eRc = Invoke-GuiExeWithEnv `
    -ExePath $UnpackedExe `
    -Arguments @() `
    -WorkingDirectory $OtherCwd `
    -EnvOverrides $e2eEnv `
    -StdOutPath $E2eOutLog `
    -StdErrPath $E2eErrLog `
    -TimeoutSeconds 90

  if ($e2eRc -ne 0) {
    Write-Host "--- e2e stdout ---"
    Get-Content -LiteralPath $E2eOutLog -ErrorAction SilentlyContinue
    Write-Host "--- e2e stderr ---"
    Get-Content -LiteralPath $E2eErrLog -ErrorAction SilentlyContinue
    throw "FAIL: unpacked jchess.exe JCHESS_E2E_SMOKE=1 exited with status $e2eRc"
  }

  Write-Host "=== Windows desktop packaging & D3D12 WARP smoke gate PASSED -> $ZipPath ==="
} finally {
  if (Test-Path -LiteralPath $WorkDir) {
    Remove-Item -LiteralPath $WorkDir -Recurse -Force -ErrorAction SilentlyContinue
  }
}
