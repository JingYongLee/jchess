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
  [string]$SmokeOutDir = "",
  [string]$InstallerOutDir = "",
  [string]$InnoCompiler = "",
  [ValidateSet("none", "signtool-pfx", "signtool-store", "external")]
  [string]$SigningMode = "none",
  [string]$ExternalSignCommand = "",
  [switch]$SkipInstallerSmoke,
  [switch]$AllowExistingUserDataSmoke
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

function Assert-ValidWindowsInstallerPe([string]$ExePath, [string]$ExpectedVersion = "") {
  if (-not (Test-Path -LiteralPath $ExePath -PathType Leaf)) {
    throw "FAIL: expected installer executable not found at $ExePath"
  }
  $bytes = [System.IO.File]::ReadAllBytes($ExePath)
  if ($bytes.Length -lt 0x100) {
    throw "FAIL: $ExePath is too small ($($bytes.Length) bytes) to be a valid PE installer"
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
  $optMagic = [System.BitConverter]::ToUInt16($bytes, $peOffset + 24)
  $isPe32 = ($machine -eq 0x014C -and $optMagic -eq 0x010B)
  $isPe32Plus = ($machine -eq 0x8664 -and $optMagic -eq 0x020B)
  if (-not ($isPe32 -or $isPe32Plus)) {
    throw ("FAIL: {0} unexpected installer PE arch/magic (machine=0x{1:X4}, magic=0x{2:X4}; expected PE32 or PE32+)" -f $ExePath, $machine, $optMagic)
  }
  $subsystem = [System.BitConverter]::ToUInt16($bytes, $peOffset + 24 + 68)
  if ($subsystem -ne 2) {
    throw "FAIL: $ExePath installer PE subsystem is $subsystem, expected 2 (IMAGE_SUBSYSTEM_WINDOWS_GUI)"
  }
  $verInfo = [System.Diagnostics.FileVersionInfo]::GetVersionInfo($ExePath)
  if ([string]::IsNullOrWhiteSpace($verInfo.ProductName) -or ($verInfo.ProductName -notmatch "JChess")) {
    throw "FAIL: $ExePath installer FileVersionInfo.ProductName missing or unexpected ('$($verInfo.ProductName)')"
  }
  if (-not [string]::IsNullOrWhiteSpace($ExpectedVersion) -and ($verInfo.FileVersion -notmatch [Regex]::Escape($ExpectedVersion))) {
    throw "FAIL: $ExePath installer FileVersion ('$($verInfo.FileVersion)') does not match expected '$ExpectedVersion'"
  }
  $archLabel = if ($isPe32Plus) { "PE32+" } else { "PE32 (Inno Setup stub)" }
  Write-Host ("OK: verified {0} GUI installer (subsystem=2, ProductName='{1}', Version='{2}', {3} bytes)" -f $archLabel, $verInfo.ProductName, $verInfo.FileVersion, $bytes.Length)
}

function Resolve-InnoCompilerPath([string]$ExplicitPath) {
  if (-not [string]::IsNullOrWhiteSpace($ExplicitPath)) {
    if (-not (Test-Path -LiteralPath $ExplicitPath -PathType Leaf)) {
      throw "FAIL: specified -InnoCompiler not found: $ExplicitPath"
    }
    return $ExplicitPath
  }
  if (-not [string]::IsNullOrWhiteSpace($env:ISCC_PATH) -and (Test-Path -LiteralPath $env:ISCC_PATH -PathType Leaf)) {
    return $env:ISCC_PATH
  }
  $cmd = Get-Command ISCC.exe -ErrorAction SilentlyContinue
  if ($null -ne $cmd) {
    return $cmd.Source
  }
  foreach ($cand in @(
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "${env:ProgramFiles}\Inno Setup 6\ISCC.exe"
  )) {
    if (Test-Path -LiteralPath $cand -PathType Leaf) {
      return $cand
    }
  }
  throw "FAIL: Inno Setup ISCC.exe not found (install via .github/actions/setup-inno-setup or pass -InnoCompiler)"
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

  $VersionJson = Get-Content -LiteralPath (Join-Path $RepoRoot "version.json") -Raw | ConvertFrom-Json
  $AppVersion = ([string]$VersionJson.version).Trim()
  if ($AppVersion -notmatch "^\d+\.\d+\.\d+$") {
    throw "FAIL: invalid version in version.json ('$AppVersion')"
  }
  if ($SigningMode -ne "none") {
    Write-Host "=== 2b. Sign staged jchess.exe before ZIP & Inno packaging (mode=$SigningMode) ==="
    & (Join-Path $RepoRoot "scripts\sign_windows_desktop.ps1") -Path $StagedExe -Mode $SigningMode -ExternalCommand $ExternalSignCommand
    if ($LASTEXITCODE -ne 0) {
      throw "FAIL: sign_windows_desktop.ps1 failed on staged jchess.exe (exit $LASTEXITCODE)"
    }
  }

  Write-Host "=== 3. Stage portable archive (jchess.exe + bundled Python 3.12.10 + assets + helper + notices + README-WINDOWS.txt) ==="
  $WinPyManifestPath = Join-Path $RepoRoot "native\windows_python.json"
  if (-not (Test-Path -LiteralPath $WinPyManifestPath -PathType Leaf)) {
    throw "FAIL: missing pinned Windows Python manifest at $WinPyManifestPath"
  }
  $WinPyManifest = Get-Content -LiteralPath $WinPyManifestPath -Raw | ConvertFrom-Json
  $PyRuntime = $WinPyManifest.runtime
  $PyUrl = [string]$PyRuntime.url
  $PyFilename = [string]$PyRuntime.filename
  $PyExpectedBytes = [int64]$PyRuntime.size_bytes
  $PyExpectedSha = ([string]$PyRuntime.sha256).ToLowerInvariant()
  if (-not $PyUrl.StartsWith("https://") -or $PyExpectedSha.Length -ne 64) {
    throw "FAIL: invalid Windows Python pin in $WinPyManifestPath"
  }
  $PyCacheDir = Join-Path $OutDirAbs "_cache\windows-python"
  New-Item -ItemType Directory -Force -Path $PyCacheDir | Out-Null
  $PyZipCached = Join-Path $PyCacheDir $PyFilename
  $needDownload = $true
  if (Test-Path -LiteralPath $PyZipCached -PathType Leaf) {
    $cachedSha = (Get-FileHash -Algorithm SHA256 -Path $PyZipCached).Hash.ToLowerInvariant()
    if ($cachedSha -eq $PyExpectedSha -and (Get-Item -LiteralPath $PyZipCached).Length -eq $PyExpectedBytes) {
      $needDownload = $false
      Write-Host "OK: reusing cached verified $PyFilename ($PyExpectedBytes bytes)"
    } else {
      Remove-Item -LiteralPath $PyZipCached -Force
    }
  }
  if ($needDownload) {
    Write-Host "Downloading pinned CPython runtime: $PyUrl"
    $PyTmp = "$PyZipCached.tmp"
    Invoke-WebRequest -Uri $PyUrl -OutFile $PyTmp -UseBasicParsing
    $dlLen = (Get-Item -LiteralPath $PyTmp).Length
    $dlSha = (Get-FileHash -Algorithm SHA256 -Path $PyTmp).Hash.ToLowerInvariant()
    if ($dlLen -ne $PyExpectedBytes -or $dlSha -ne $PyExpectedSha) {
      Remove-Item -LiteralPath $PyTmp -Force -ErrorAction SilentlyContinue
      throw "FAIL: $PyFilename integrity mismatch (got len=$dlLen sha=$dlSha, expected len=$PyExpectedBytes sha=$PyExpectedSha)"
    }
    Move-Item -LiteralPath $PyTmp -Destination $PyZipCached -Force
    Write-Host "OK: downloaded and verified $PyFilename (sha256=$dlSha)"
  }
  $StagedPyDir = Join-Path $StageDir "python"
  New-Item -ItemType Directory -Force -Path $StagedPyDir | Out-Null
  Expand-Archive -Path $PyZipCached -DestinationPath $StagedPyDir -Force
  $StagedPyPth = Join-Path $StagedPyDir "python312._pth"
  if (-not (Test-Path -LiteralPath $StagedPyPth -PathType Leaf)) {
    throw "FAIL: bundled Python missing expected python312._pth at $StagedPyPth"
  }
  $PthContent = "python312.zip`r`n.`r`nLib\site-packages`r`nimport site`r`n"
  [System.IO.File]::WriteAllText($StagedPyPth, $PthContent, [System.Text.UTF8Encoding]::new($false))
  $StagedPyExe = Join-Path $StagedPyDir "python.exe"
  foreach ($pyReq in @($StagedPyExe, $StagedPyPth, (Join-Path $StagedPyDir "LICENSE.txt"))) {
    if (-not (Test-Path -LiteralPath $pyReq -PathType Leaf)) {
      throw "FAIL: bundled Python missing required file: $pyReq"
    }
  }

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

  # Verify bundled Python runtime TLS roots, stdlib modules, and sys_caps DXGI probe before packaging
  $pySelfTest = & $StagedPyExe -X utf8 -B -c "import sys, ssl, ctypes, sqlite3, winsound, zipfile; assert sys.version_info >= (3, 12); n = len(ssl.create_default_context().get_ca_certs()); assert n > 0, 'empty Windows cert store'; print(f'BUNDLED_PY_OK|{sys.version.split()[0]}|certs={n}')"
  if ($LASTEXITCODE -ne 0 -or ($pySelfTest -notmatch "^BUNDLED_PY_OK\|")) {
    throw "FAIL: bundled Python self-test failed (rc=$LASTEXITCODE, out='$pySelfTest')"
  }
  Write-Host "OK: $pySelfTest"
  $pyCapsOut = & $StagedPyExe -X utf8 -B (Join-Path $StageDir "scripts\desktop_host_helper.py") sys_caps
  if ($LASTEXITCODE -ne 0 -or ($pyCapsOut.Trim() -notmatch "^\d+\|\d+\|\d+$")) {
    throw "FAIL: bundled Python sys_caps failed (rc=$LASTEXITCODE, out='$pyCapsOut')"
  }
  Write-Host "OK: bundled Python sys_caps -> $($pyCapsOut.Trim())"

  $ReadmeWindows = @"
JChess for Windows (x86-64)
===========================

Quick Start
-----------
1. Extract this entire archive to a folder you own (for example, C:\Tools\JChess\).
   Keep jchess.exe alongside the assets\, python\, and scripts\ folders.
2. Double-click jchess.exe to launch.
3. Unsigned preview builds may trigger Microsoft Defender SmartScreen
   ("Windows protected your PC"). Verify the SHA-256 checksum against
   SHA256SUMS.txt from GitHub Releases, then click "More info" -> "Run anyway".

Data & Settings
---------------
- Your saved games, repertoire, and preferences are stored in:
    %LOCALAPPDATA%\jchess\jchess_state.db
- Exporting PGN, PNG, or GIF opens the native Windows Save dialog (defaulting to
  %USERPROFILE%\Downloads).
- UI language follows your Windows display locale automatically (override via
  Settings -> Language or the LANG environment variable).

Local Chess Engines (BYO Stockfish .exe)
----------------------------------------
- Core offline study, Pass & Play, SQLite storage, and native clipboard copy/paste
  require zero external dependencies.
- Dedicated GPU VRAM (AMD, Intel, NVIDIA) is probed automatically via DXGI 1.1
  for Leela Chess Zero (Lc0) GPU gating.
- To enable local analysis and computer opponents, download Stockfish (or another
  UCI engine .exe) and either place it in an engines\ folder next to jchess.exe,
  add it to PATH, or register it in Settings -> Engines.

Bundled Python 3.12 Runtime & Maia-2
------------------------------------
- Online Lichess Explorer / OAuth sign-in, Chess.com public archives, sound effects,
  and the native Browse .exe file picker work out of the box using the bundled
  python\3.12.10 runtime (no system Python installation required).
- Downloading Maia-2 automatically fetches SHA-256-verified numpy and onnxruntime
  wheels into %LOCALAPPDATA%\jchess\python\site-packages.

Known Limitations
-----------------
- Nearby Match (Bluetooth Low Energy) is not yet available on Windows.
- Report hardware GPU, HiDPI, or installer issues at:
  https://github.com/JingYongLee/jchess/issues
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

  $InstallerPath = ""
  if (-not [string]::IsNullOrWhiteSpace($InstallerOutDir)) {
    Write-Host "=== 3b. Compile Inno Setup per-user installer (from same staged tree incl. python\) ==="
    $InstallerOutAbs = Resolve-FullPath $InstallerOutDir
    New-Item -ItemType Directory -Force -Path $InstallerOutAbs | Out-Null
    $IsccExe = Resolve-InnoCompilerPath $InnoCompiler
    $IssPath = Join-Path $RepoRoot "packaging\windows\jchess.iss"
    $isccArgs = @(
      "/DAppVersion=$AppVersion",
      "/DStageDir=$StageDir",
      "/DRepoRoot=$RepoRoot",
      "/DOutputDir=$InstallerOutAbs"
    )
    if ($SigningMode -ne "none") {
      $signScript = Join-Path $RepoRoot "scripts\sign_windows_desktop.ps1"
      $signCmd = "pwsh -NoProfile -File `$q$signScript`$q -Mode $SigningMode -Path `$f"
      if (-not [string]::IsNullOrWhiteSpace($ExternalSignCommand)) {
        $signCmd = "$signCmd -ExternalCommand `$q$ExternalSignCommand`$q"
      }
      $isccArgs += "/DSigning=1"
      $isccArgs += "/Sjchesssign=$signCmd"
    }
    $isccArgs += $IssPath
    & $IsccExe @isccArgs
    if ($LASTEXITCODE -ne 0) {
      throw "FAIL: ISCC.exe exited with status $LASTEXITCODE"
    }
    $InstallerName = "jchess-$AppVersion-windows-x86_64-setup.exe"
    $InstallerPath = Join-Path $InstallerOutAbs $InstallerName
    if (-not (Test-Path -LiteralPath $InstallerPath -PathType Leaf)) {
      throw "FAIL: expected Inno Setup installer not found at $InstallerPath"
    }
    if ($SigningMode -ne "none") {
      # ISCC already signed the setup binary and embedded uninstaller via /Sjchesssign=...;
      # verify the final Authenticode signature here without double-signing.
      $instSig = Get-AuthenticodeSignature -FilePath $InstallerPath
      if ($instSig.Status -ne "Valid") {
        throw "FAIL: ISCC-signed installer $InstallerPath Authenticode signature invalid: $($instSig.Status) ($($instSig.StatusMessage))"
      }
      Write-Host "OK: verified ISCC-signed Authenticode signature on $InstallerPath ($($instSig.SignerCertificate.Subject))"
    }
    Assert-ValidWindowsInstallerPe -ExePath $InstallerPath -ExpectedVersion $AppVersion
    $instHash = (Get-FileHash -Algorithm SHA256 -Path $InstallerPath).Hash.ToLowerInvariant()
    $instShaPath = "$InstallerPath.sha256"
    [System.IO.File]::WriteAllText($instShaPath, "$instHash  $InstallerName`n", [System.Text.UTF8Encoding]::new($false))
    Write-Host "OK: packaged installer $InstallerPath ($((Get-Item -LiteralPath $InstallerPath).Length) bytes, sha256=$instHash)"
  }

  # Remove staging dir before unpacking/installer smoke so neither can resolve build-tree files
  Remove-Item -LiteralPath $StageDir -Recurse -Force

  Write-Host "=== 4. Unpack portable ZIP into path with spaces & verify D3D12 WARP headless render ==="
  New-Item -ItemType Directory -Force -Path $VerifyDir | Out-Null
  Expand-Archive -Path $ZipPath -DestinationPath $VerifyDir -Force

  $UnpackedExe = Join-Path $VerifyDir "jchess.exe"
  $UnpackedPyExe = Join-Path $VerifyDir "python\python.exe"
  $UnpackedPyPth = Join-Path $VerifyDir "python\python312._pth"
  $UnpackedAssets = Join-Path $VerifyDir "assets"
  $UnpackedOpenings = Join-Path $VerifyDir "assets\openings\names.tsv"
  $UnpackedHelper = Join-Path $VerifyDir "scripts\desktop_host_helper.py"
  foreach ($req in @($UnpackedExe, $UnpackedPyExe, $UnpackedPyPth, $UnpackedOpenings, $UnpackedHelper, (Join-Path $VerifyDir "LICENSE"), (Join-Path $VerifyDir "THIRD_PARTY_NOTICES.md"), (Join-Path $VerifyDir "README-WINDOWS.txt"))) {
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
    -EnvRemove @("JCHESS_ASSETS_DIR", "JCHESS_OPENINGS_PATH", "JCHESS_DB_PATH", "JCHESS_HELPER_PATH", "JCHESS_PYTHON_PATH") `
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

    Write-Host "=== 4b. Build temporary Dev binary & capture 6 Windows L2 VRT presets (outside portable ZIP) ==="
    $VrtExe = Join-Path $VerifyDir "jchess-desktop-vrt.exe"
    $prevVrtBloodCpu = $env:BLOOD_CPU
    $env:BLOOD_CPU = "x86-64"
    try {
      & blood build app_desktop.dev.main -o $VrtExe
      if ($LASTEXITCODE -ne 0) {
        throw "FAIL: blood build app_desktop.dev.main exited with status $LASTEXITCODE"
      }
    } finally {
      if ($null -eq $prevVrtBloodCpu) {
        Remove-Item Env:BLOOD_CPU -ErrorAction SilentlyContinue
      } else {
        $env:BLOOD_CPU = $prevVrtBloodCpu
      }
    }
    Assert-ValidWindowsGuiPe $VrtExe

    $VrtPresets = @(
      "analysis_dark",
      "analysis_light",
      "menu_sheet",
      "settings_dark",
      "play_setup",
      "engines_sheet"
    )
    foreach ($preset in $VrtPresets) {
      $VrtData = Join-Path $WorkDir ("isolated-vrt-" + $preset)
      New-Item -ItemType Directory -Force -Path $VrtData | Out-Null
      $outPng = Join-Path $SmokeOutAbs ("{0}.png" -f $preset)
      $vrtOutLog = Join-Path $WorkDir ("vrt_{0}_stdout.log" -f $preset)
      $vrtErrLog = Join-Path $WorkDir ("vrt_{0}_stderr.log" -f $preset)
      $vrtEnv = @{
        "BLOOD_UI_FORCE_WARP"   = "1"
        "LOCALAPPDATA"          = $VrtData
        "JCHESS_VRT_STATE"      = $preset
        "JCHESS_ENGINE_PATH"    = ""
        "JCHESS_DEV_INVARIANTS" = "fail"
      }
      $vrtRc = Invoke-GuiExeWithEnv `
        -ExePath $VrtExe `
        -Arguments @("--headless-render", $outPng, "--frames", "3") `
        -WorkingDirectory $OtherCwd `
        -EnvOverrides $vrtEnv `
        -EnvRemove @("JCHESS_ASSETS_DIR", "JCHESS_OPENINGS_PATH", "JCHESS_DB_PATH", "JCHESS_HELPER_PATH", "JCHESS_PYTHON_PATH") `
        -StdOutPath $vrtOutLog `
        -StdErrPath $vrtErrLog `
        -TimeoutSeconds 90
      if ($vrtRc -ne 0) {
        Write-Host "--- vrt $preset stdout ---"
        Get-Content -LiteralPath $vrtOutLog -ErrorAction SilentlyContinue
        Write-Host "--- vrt $preset stderr ---"
        Get-Content -LiteralPath $vrtErrLog -ErrorAction SilentlyContinue
        throw "FAIL: Windows L2 VRT preset '$preset' exited with status $vrtRc"
      }
      Assert-ValidPng $outPng
    }
    Remove-Item -LiteralPath $VrtExe -Force -ErrorAction SilentlyContinue

    $vrtValidator = Join-Path $RepoRoot "scripts\diff_ios_vrt.py"
    $pyCmd = Get-Command python -ErrorAction SilentlyContinue
    $validatorPy = if ($null -ne $pyCmd) { $pyCmd.Source } else { $UnpackedPyExe }
    & $validatorPy -X utf8 $vrtValidator $SmokeOutAbs --platform windows-desktop --min-screens 7
    if ($LASTEXITCODE -ne 0) {
      throw "FAIL: diff_ios_vrt.py rejected Windows L2 VRT captures in $SmokeOutAbs"
    }
    Write-Host "OK: validated 7 Windows L2 VRT captures + manifest.jsonl in $SmokeOutAbs"
  }

  Write-Host "=== 5. Interactive E2E smoke test on unpacked binary (no resource overrides, stripped PATH, WARP, invariants=fail) ==="
  $IsolatedE2eData = Join-Path $WorkDir "isolated-e2e-localappdata"
  New-Item -ItemType Directory -Force -Path $IsolatedE2eData | Out-Null
  $E2eOutLog = Join-Path $WorkDir "e2e_stdout.log"
  $E2eErrLog = Join-Path $WorkDir "e2e_stderr.log"
  $StrippedPath = "$($env:SystemRoot)\System32;$($env:SystemRoot)"
  $e2eEnv = @{
    "BLOOD_UI_FORCE_WARP"   = "1"
    "LOCALAPPDATA"          = $IsolatedE2eData
    "PATH"                  = $StrippedPath
    "JCHESS_E2E_SMOKE"      = "1"
    "JCHESS_DEV_INVARIANTS" = "fail"
    "JCHESS_ENGINE_PATH"    = ""
  }
  $e2eRc = Invoke-GuiExeWithEnv `
    -ExePath $UnpackedExe `
    -Arguments @() `
    -WorkingDirectory $OtherCwd `
    -EnvOverrides $e2eEnv `
    -EnvRemove @("JCHESS_ASSETS_DIR", "JCHESS_OPENINGS_PATH", "JCHESS_DB_PATH", "JCHESS_HELPER_PATH", "JCHESS_PYTHON_PATH") `
    -StdOutPath $E2eOutLog `
    -StdErrPath $E2eErrLog `
    -TimeoutSeconds 90

  $e2eOutText = Get-Content -LiteralPath $E2eOutLog -Raw -ErrorAction SilentlyContinue
  $e2eErrText = Get-Content -LiteralPath $E2eErrLog -Raw -ErrorAction SilentlyContinue
  $e2eCombined = "$e2eOutText`n$e2eErrText"
  if ($e2eRc -ne 0 -or ($e2eCombined -notmatch "E2E_SMOKE_OK")) {
    Write-Host "--- e2e stdout ---"
    Write-Host $e2eOutText
    Write-Host "--- e2e stderr ---"
    Write-Host $e2eErrText
    throw "FAIL: unpacked jchess.exe JCHESS_E2E_SMOKE=1 exited with status $e2eRc (or missing E2E_SMOKE_OK)"
  }
  $expectedBundledPy = [Regex]::Escape($UnpackedPyExe)
  if ($e2eCombined -notmatch "E2E_SMOKE_PYTHON\|$expectedBundledPy") {
    Write-Host "--- e2e stderr ---"
    Write-Host $e2eErrText
    throw "FAIL: stripped-PATH E2E smoke did not resolve bundled Python ($UnpackedPyExe)"
  }
  Write-Host "OK: stripped-PATH E2E smoke resolved bundled Python ($UnpackedPyExe)"
  if ($e2eCombined -notmatch "E2E_SMOKE_RESOURCES\|openings=(\d+)\|fonts_ok=1\|pieces_ok=1") {
    Write-Host "--- e2e stderr ---"
    Write-Host $e2eErrText
    throw "FAIL: no-override E2E smoke did not report bound bundled resources (expected E2E_SMOKE_RESOURCES|openings=<N>|fonts_ok=1|pieces_ok=1)"
  }
  $loadedOpenings = [int]$Matches[1]
  if ($loadedOpenings -le 0) {
    throw "FAIL: no-override E2E smoke reported openings=$loadedOpenings (expected > 0)"
  }
  $ExpectedE2eDb = Join-Path $IsolatedE2eData "jchess\jchess_state.db"
  if (-not (Test-Path -LiteralPath $ExpectedE2eDb -PathType Leaf) -or (Get-Item -LiteralPath $ExpectedE2eDb).Length -le 0) {
    throw "FAIL: no-override E2E smoke did not persist non-empty %LOCALAPPDATA%\jchess\jchess_state.db at $ExpectedE2eDb"
  }
  Write-Host ("OK: verified no-override E2E resource binding (openings={0}, fonts_ok=1, pieces_ok=1) & SQLite save" -f $loadedOpenings)

  Write-Host "=== 6. Missing-resource negative control (proves resource check is non-vacuous) ==="
  $NegDir = Join-Path $WorkDir "JChess Negative Control"
  $NegData = Join-Path $WorkDir "isolated-neg-localappdata"
  New-Item -ItemType Directory -Force -Path $NegData | Out-Null
  Copy-Item -LiteralPath $VerifyDir -Destination $NegDir -Recurse -Force
  Remove-Item -LiteralPath (Join-Path $NegDir "assets\openings\names.tsv") -Force
  $negEdges = Join-Path $NegDir "assets\openings\edges.tsv"
  if (Test-Path -LiteralPath $negEdges -PathType Leaf) {
    Remove-Item -LiteralPath $negEdges -Force
  }
  $NegExe = Join-Path $NegDir "jchess.exe"
  $NegOutLog = Join-Path $WorkDir "neg_stdout.log"
  $NegErrLog = Join-Path $WorkDir "neg_stderr.log"
  $negEnv = @{
    "BLOOD_UI_FORCE_WARP"   = "1"
    "LOCALAPPDATA"          = $NegData
    "JCHESS_E2E_SMOKE"      = "1"
    "JCHESS_DEV_INVARIANTS" = "fail"
    "JCHESS_ENGINE_PATH"    = ""
  }
  $negRc = Invoke-GuiExeWithEnv `
    -ExePath $NegExe `
    -Arguments @() `
    -WorkingDirectory $OtherCwd `
    -EnvOverrides $negEnv `
    -EnvRemove @("JCHESS_ASSETS_DIR", "JCHESS_OPENINGS_PATH", "JCHESS_DB_PATH", "JCHESS_HELPER_PATH", "JCHESS_PYTHON_PATH") `
    -StdOutPath $NegOutLog `
    -StdErrPath $NegErrLog `
    -TimeoutSeconds 90

  $negOutText = Get-Content -LiteralPath $NegOutLog -Raw -ErrorAction SilentlyContinue
  $negErrText = Get-Content -LiteralPath $NegErrLog -Raw -ErrorAction SilentlyContinue
  $negCombined = "$negOutText`n$negErrText"
  if ($negRc -eq 0 -or ($negCombined -match "E2E_SMOKE_OK")) {
    Write-Host "--- neg stderr ---"
    Write-Host $negErrText
    throw "FAIL: missing-resource negative control unexpectedly passed (rc=$negRc)"
  }
  if ($negCombined -notmatch "E2E_SMOKE_RESOURCES\|openings=0\|fonts_ok=1\|pieces_ok=1") {
    Write-Host "--- neg stderr ---"
    Write-Host $negErrText
    throw "FAIL: missing-resource negative control did not report openings=0 with fonts_ok=1|pieces_ok=1"
  }
  Write-Host "OK: missing-resource negative control failed cleanly with openings=0"

  if (-not [string]::IsNullOrWhiteSpace($InstallerPath) -and (-not $SkipInstallerSmoke)) {
    Write-Host "=== 7. Silent per-user install / upgrade / uninstall lifecycle smoke (preserving %LOCALAPPDATA%\jchess) ==="
    $InstallDir = Join-Path $env:LOCALAPPDATA "Programs\JChess"
    $UserDataDir = Join-Path $env:LOCALAPPDATA "jchess"
    $UserDbSentinel = Join-Path $UserDataDir "jchess_state.db"
    if ((Test-Path -LiteralPath $UserDataDir) -and (-not $AllowExistingUserDataSmoke)) {
      throw "FAIL: refusing to run installer lifecycle smoke when $UserDataDir already exists (pass -AllowExistingUserDataSmoke or -SkipInstallerSmoke locally)"
    }
    $createdSentinel = $false
    $sentinelText = ""
    try {
      New-Item -ItemType Directory -Force -Path $UserDataDir | Out-Null
      if (-not (Test-Path -LiteralPath $UserDbSentinel -PathType Leaf)) {
        $sentinelText = "JCHESS_UNINSTALL_PRESERVE_SENTINEL_" + [Guid]::NewGuid().ToString("N")
        [System.IO.File]::WriteAllText($UserDbSentinel, $sentinelText, [System.Text.UTF8Encoding]::new($false))
        $createdSentinel = $true
      } else {
        $sentinelText = [System.IO.File]::ReadAllText($UserDbSentinel)
      }

      $installLog1 = Join-Path $WorkDir "inno_install_1.log"
      $p1 = Start-Process -FilePath $InstallerPath -Wait -PassThru -ArgumentList @(
        "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", "/LOG=$installLog1"
      )
      if ($p1.ExitCode -ne 0) {
        throw "FAIL: silent install exited with status $($p1.ExitCode) (log: $installLog1)"
      }

      $InstalledExe = Join-Path $InstallDir "jchess.exe"
      $InstalledPy = Join-Path $InstallDir "python\python.exe"
      $ProgramsDir = [Environment]::GetFolderPath("Programs")
      $StartMenuLnk = Join-Path $ProgramsDir "JChess\JChess.lnk"
      $ArpKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{8E6B7E3C-2C4B-4F0B-9F6D-6A3B2D8A5C71}_is1"
      foreach ($reqInst in @($InstalledExe, $InstalledPy, (Join-Path $InstallDir "assets\openings\names.tsv"), (Join-Path $InstallDir "scripts\desktop_host_helper.py"), $StartMenuLnk)) {
        if (-not (Test-Path -LiteralPath $reqInst -PathType Leaf)) {
          throw "FAIL: installed layout missing expected file: $reqInst"
        }
      }
      if (-not (Test-Path -LiteralPath $ArpKey)) {
        throw "FAIL: expected HKCU Add/Remove Programs uninstall key missing: $ArpKey"
      }
      Assert-ValidWindowsGuiPe $InstalledExe

      # Verify installed binary runs headless WARP + E2E smoke with stripped PATH (proves installed python\python.exe)
      $InstSmokeData = Join-Path $WorkDir "isolated-inst-smoke-localappdata"
      New-Item -ItemType Directory -Force -Path $InstSmokeData | Out-Null
      $InstOutLog = Join-Path $WorkDir "inst_e2e_stdout.log"
      $InstErrLog = Join-Path $WorkDir "inst_e2e_stderr.log"
      $instRc = Invoke-GuiExeWithEnv `
        -ExePath $InstalledExe `
        -Arguments @() `
        -WorkingDirectory $OtherCwd `
        -EnvOverrides @{
          "BLOOD_UI_FORCE_WARP"   = "1"
          "LOCALAPPDATA"          = $InstSmokeData
          "PATH"                  = $StrippedPath
          "JCHESS_E2E_SMOKE"      = "1"
          "JCHESS_DEV_INVARIANTS" = "fail"
          "JCHESS_ENGINE_PATH"    = ""
        } `
        -EnvRemove @("JCHESS_ASSETS_DIR", "JCHESS_OPENINGS_PATH", "JCHESS_DB_PATH", "JCHESS_HELPER_PATH", "JCHESS_PYTHON_PATH") `
        -StdOutPath $InstOutLog `
        -StdErrPath $InstErrLog `
        -TimeoutSeconds 90
      $instCombined = (Get-Content -LiteralPath $InstOutLog -Raw -ErrorAction SilentlyContinue) + "`n" + (Get-Content -LiteralPath $InstErrLog -Raw -ErrorAction SilentlyContinue)
      if ($instRc -ne 0 -or ($instCombined -notmatch "E2E_SMOKE_OK") -or ($instCombined -notmatch ("E2E_SMOKE_PYTHON\|" + [Regex]::Escape($InstalledPy)))) {
        throw "FAIL: installed jchess.exe E2E smoke failed (rc=$instRc)"
      }
      Write-Host "OK: installed jchess.exe passed stripped-PATH WARP E2E smoke"

      # Silent in-place upgrade smoke
      $installLog2 = Join-Path $WorkDir "inno_upgrade.log"
      $p2 = Start-Process -FilePath $InstallerPath -Wait -PassThru -ArgumentList @(
        "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", "/LOG=$installLog2"
      )
      if ($p2.ExitCode -ne 0) {
        throw "FAIL: silent upgrade exited with status $($p2.ExitCode) (log: $installLog2)"
      }
      if ([System.IO.File]::ReadAllText($UserDbSentinel) -ne $sentinelText) {
        throw "FAIL: silent upgrade altered user data sentinel $UserDbSentinel"
      }
      Write-Host "OK: silent upgrade succeeded and preserved user data"

      # Silent uninstall smoke (with bounded wait for Inno's temp uninstaller process)
      $unins = Get-ChildItem -LiteralPath $InstallDir -Filter "unins*.exe" | Select-Object -First 1
      if ($null -eq $unins) {
        throw "FAIL: Inno Setup uninstaller not found in $InstallDir"
      }
      $uninsLog = Join-Path $WorkDir "inno_uninstall.log"
      $u = Start-Process -FilePath $unins.FullName -Wait -PassThru -WorkingDirectory $WorkDir -ArgumentList @(
        "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/LOG=$uninsLog"
      )
      if ($u.ExitCode -ne 0) {
        throw "FAIL: silent uninstall exited with status $($u.ExitCode) (log: $uninsLog)"
      }
      $deadline = (Get-Date).AddSeconds(30)
      while ((Get-Date) -lt $deadline) {
        if ((-not (Test-Path -LiteralPath $InstalledExe)) -and (-not (Test-Path -LiteralPath $StartMenuLnk)) -and (-not (Test-Path -LiteralPath $ArpKey))) {
          break
        }
        Start-Sleep -Milliseconds 250
      }
      if (Test-Path -LiteralPath $InstalledExe) {
        throw "FAIL: silent uninstall left $InstalledExe behind"
      }
      if (Test-Path -LiteralPath $StartMenuLnk) {
        throw "FAIL: silent uninstall left Start Menu shortcut $StartMenuLnk behind"
      }
      if (Test-Path -LiteralPath $ArpKey) {
        throw "FAIL: silent uninstall left HKCU Uninstall registry key $ArpKey behind"
      }
      if (-not (Test-Path -LiteralPath $UserDbSentinel -PathType Leaf)) {
        throw "FAIL: silent uninstall DELETED user data sentinel $UserDbSentinel"
      }
      if ([System.IO.File]::ReadAllText($UserDbSentinel) -ne $sentinelText) {
        throw "FAIL: silent uninstall corrupted user data sentinel $UserDbSentinel"
      }
      Write-Host "OK: silent uninstall removed app/shortcut/ARP and preserved %LOCALAPPDATA%\jchess\jchess_state.db byte-for-byte"
    } finally {
      if ($createdSentinel) {
        Remove-Item -LiteralPath $UserDbSentinel -Force -ErrorAction SilentlyContinue
        if ((Test-Path -LiteralPath $UserDataDir) -and ((Get-ChildItem -LiteralPath $UserDataDir -Force).Count -eq 0)) {
          Remove-Item -LiteralPath $UserDataDir -Force -ErrorAction SilentlyContinue
        }
      }
    }
  }

  Write-Host "=== Windows desktop packaging & D3D12 WARP smoke gate PASSED -> $ZipPath ==="
} finally {
  if (Test-Path -LiteralPath $WorkDir) {
    Remove-Item -LiteralPath $WorkDir -Recurse -Force -ErrorAction SilentlyContinue
  }
}
