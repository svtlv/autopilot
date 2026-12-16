# Install the autopilot CLI on Windows. It needs no administrator rights.
#
#   irm https://raw.githubusercontent.com/svtlv/autopilot/master/scripts/install-windows.ps1 | iex
#
# The script block keeps its preferences out of the caller's session when run through `irm ... | iex`.
# It downloads the release archive, checks its SHA-256 against checksums.txt, checks the archive
# members, runs the extracted launcher with --version and only then changes the install folder.
# The files go to one folder: autopilot.cmd and lib\ side by side.
#
# Variables:
#   AUTOPILOT_VERSION          a pinned tag, for example v1.0.0 (default: the latest release)
#   AUTOPILOT_INSTALL_DIR      the whole install folder (default: %LOCALAPPDATA%\Programs\autopilot).
#                              The Linux and macOS script has no such variable: it uses
#                              AUTOPILOT_BIN_DIR for the folder of its link.
#   AUTOPILOT_RELEASE_DIR      a local folder with the archive and checksums.txt (offline install
#                              and tests; it needs AUTOPILOT_VERSION)
#   AUTOPILOT_NO_PATH_UPDATE   1: do not write the user PATH in the registry (tests)
#   AUTOPILOT_INSTALL_TEST_FAIL  1: test only. Fail after the new lib folder is copied, to test the rollback
& {
    $ErrorActionPreference = "Stop"
    Set-StrictMode -Version Latest
    $ProgressPreference = "SilentlyContinue"
    # Windows PowerShell 5.1 can default to TLS 1.0, which GitHub refuses
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    }
    catch { }

    # Python 3.9 or newer first, before any download (the launcher needs it). Each check runs with
    # a local Continue: a Store stub or a stderr line must not stop the script under 5.1.
    $pythonCheck = 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)'
    $havePython = $false
    foreach ($candidate in @(@('python3'), @('python'), @('py', '-3'))) {
        if (-not (Get-Command $candidate[0] -ErrorAction SilentlyContinue)) { continue }
        $extra = @($candidate | Select-Object -Skip 1)
        $previousPreference = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        try {
            & $candidate[0] @extra -c $pythonCheck 2>&1 | Out-Null
            if ($LASTEXITCODE -eq 0) { $havePython = $true }
        }
        catch { }
        finally { $ErrorActionPreference = $previousPreference }
        if ($havePython) { break }
    }
    if (-not $havePython) {
        throw ("autopilot needs Python 3.9 or newer, and none was found. Install it first:`n" +
            "  winget install Python.Python.3.13`n" +
            "  or https://www.python.org/downloads/`n" +
            "Then run this installer again.")
    }

    $repository = "svtlv/autopilot"
    $onWindows = ($env:OS -eq "Windows_NT")
    $installDirectory = if ($env:AUTOPILOT_INSTALL_DIR) { $env:AUTOPILOT_INSTALL_DIR } else { Join-Path (Join-Path $env:LOCALAPPDATA "Programs") "autopilot" }
    $releaseDirectory = $env:AUTOPILOT_RELEASE_DIR

    $headers = @{ "User-Agent" = "autopilot-installer" }
    $tag = $env:AUTOPILOT_VERSION
    if (-not $tag) {
        if ($releaseDirectory) { throw "autopilot installer: AUTOPILOT_RELEASE_DIR needs AUTOPILOT_VERSION" }
        $latest = Invoke-RestMethod -UseBasicParsing -Headers $headers -Uri "https://api.github.com/repos/$repository/releases/latest"
        $tag = if ($latest -and $latest.PSObject.Properties["tag_name"]) { [string]$latest.tag_name } else { "" }
    }
    # The same tag format as TAG_PATTERN of scripts/build_release.py (a test compares them). \z, not $:
    # $ also matches before a final line end.
    if ($tag -cnotmatch '^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-[0-9a-z-]+(\.[0-9a-z-]+)*)?\z') {
        throw "autopilot installer: invalid release tag: $tag"
    }
    $version = $tag.Substring(1)
    $archive = "autopilot_${version}_windows.zip"
    $download = "https://github.com/$repository/releases/download/$tag"

    $temporaryDirectory = Join-Path ([System.IO.Path]::GetTempPath()) ("autopilot-" + [guid]::NewGuid())
    $archivePath = Join-Path $temporaryDirectory $archive
    $checksumsPath = Join-Path $temporaryDirectory "checksums.txt"
    $extractPath = Join-Path $temporaryDirectory "extract"

    try {
        New-Item -ItemType Directory -Path $extractPath -Force | Out-Null
        if ($releaseDirectory) {
            Write-Host "Copying autopilot $version from $releaseDirectory..."
            foreach ($name in @($archive, "checksums.txt")) {
                $source = Join-Path $releaseDirectory $name
                if (-not (Test-Path -LiteralPath $source -PathType Leaf)) {
                    throw "autopilot installer: cannot copy $name from $releaseDirectory"
                }
                Copy-Item -LiteralPath $source -Destination (Join-Path $temporaryDirectory $name) -Force
            }
        }
        else {
            Write-Host "Downloading autopilot $version for windows..."
            Invoke-WebRequest -UseBasicParsing -Headers $headers -Uri "$download/$archive" -OutFile $archivePath
            Invoke-WebRequest -UseBasicParsing -Headers $headers -Uri "$download/checksums.txt" -OutFile $checksumsPath
        }

        $expected = @(Get-Content -LiteralPath $checksumsPath | ForEach-Object {
                $fields = @(-split $_)
                if ($fields.Count -eq 2 -and $fields[1] -ceq $archive) { $fields[0] }
            })
        if ($expected.Count -ne 1 -or $expected[0] -notmatch '^[a-fA-F0-9]{64}\z') {
            throw "autopilot installer: missing or invalid checksum for $archive"
        }
        # .NET, not Get-FileHash and Expand-Archive: both are script modules, and Windows PowerShell
        # does not find them when PowerShell 7 started it (it inherits PSModulePath).
        $sha256 = [System.Security.Cryptography.SHA256]::Create()
        $stream = [System.IO.File]::OpenRead($archivePath)
        try { $actual = [System.BitConverter]::ToString($sha256.ComputeHash($stream)).Replace("-", "") }
        finally {
            $stream.Dispose()
            $sha256.Dispose()
        }
        if ($actual -ne $expected[0]) {
            throw "autopilot installer: checksum mismatch for $archive"
        }

        # List the members before any extraction: no absolute path, no drive, no .. segment
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        $zip = [System.IO.Compression.ZipFile]::OpenRead($archivePath)
        try {
            $count = 0
            foreach ($entry in $zip.Entries) {
                $count++
                $entryName = $entry.FullName
                if ($entryName -match '^[\\/]' -or $entryName -match '^[A-Za-z]:' -or $entryName -match '(^|[\\/])\.\.([\\/]|\z)') {
                    throw "autopilot installer: unsafe archive member: $entryName"
                }
            }
            if ($count -eq 0) { throw "autopilot installer: unsafe archive member: $archive is empty" }
        }
        finally { $zip.Dispose() }

        [System.IO.Compression.ZipFile]::ExtractToDirectory($archivePath, $extractPath)
        $sourceLauncher = Join-Path $extractPath "autopilot.cmd"
        $sourceLib = Join-Path $extractPath "lib"
        if (-not (Test-Path -LiteralPath $sourceLauncher -PathType Leaf)) {
            throw "autopilot installer: the archive has no autopilot.cmd"
        }
        if (-not (Test-Path -LiteralPath (Join-Path $sourceLib "autopilot.py") -PathType Leaf)) {
            throw "autopilot installer: the archive has no lib\autopilot.py"
        }
        $links = @(Get-ChildItem -LiteralPath $extractPath -Recurse -Force | Where-Object { ($_.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0 })
        if ($links.Count -gt 0) {
            throw "autopilot installer: unsafe archive member: a link"
        }

        # Run the extracted launcher before any change of the install folder. PYTHONDONTWRITEBYTECODE:
        # no __pycache__ may enter the extracted tree. A .cmd file cannot run on another system.
        if ($onWindows) {
            $previousPreference = $ErrorActionPreference
            $ErrorActionPreference = "Continue"
            $previousBytecode = $env:PYTHONDONTWRITEBYTECODE
            $env:PYTHONDONTWRITEBYTECODE = "1"
            try {
                $output = @(& $sourceLauncher --version 2>&1 | ForEach-Object { "$_" })
                $exitCode = $LASTEXITCODE
            }
            finally {
                if ($null -eq $previousBytecode) { Remove-Item Env:\PYTHONDONTWRITEBYTECODE -ErrorAction SilentlyContinue }
                else { $env:PYTHONDONTWRITEBYTECODE = $previousBytecode }
                $ErrorActionPreference = $previousPreference
            }
            $line = ($output -join "`n").Trim()
            if ($exitCode -ne 0) { throw "autopilot installer: the extracted launcher failed: $line" }
            if ($line -ne "autopilot $version") {
                throw "autopilot installer: the extracted launcher printed `"$line`", not `"autopilot $version`""
            }
        }

        # From here the install changes. Old lib\ goes aside first and comes back on any error.
        New-Item -ItemType Directory -Path $installDirectory -Force | Out-Null
        $targetLib = Join-Path $installDirectory "lib"
        $oldLib = Join-Path $installDirectory "lib.old"
        $targetLauncher = Join-Path $installDirectory "autopilot.cmd"
        $newLauncher = Join-Path $installDirectory "autopilot.cmd.new"
        if (Test-Path -LiteralPath $oldLib) {
            # a stop of an earlier run: keep it as lib when lib is gone, else drop it
            if (Test-Path -LiteralPath $targetLib) { Remove-Item -LiteralPath $oldLib -Recurse -Force }
            else { Move-Item -LiteralPath $oldLib -Destination $targetLib }
        }
        $hadLib = Test-Path -LiteralPath $targetLib
        if ($hadLib) {
            try { Move-Item -LiteralPath $targetLib -Destination $oldLib }
            catch {
                throw "autopilot installer: cannot replace $targetLib. Close any running autopilot, then run this installer again. $($_.Exception.Message)"
            }
        }
        try {
            Copy-Item -LiteralPath $sourceLib -Destination $targetLib -Recurse -Force
            if ($env:AUTOPILOT_INSTALL_TEST_FAIL -eq "1") { throw "test failure after the copy of lib" }
            foreach ($name in @("LICENSE", "README.md")) {
                $extraFile = Join-Path $extractPath $name
                if (Test-Path -LiteralPath $extraFile -PathType Leaf) {
                    Copy-Item -LiteralPath $extraFile -Destination (Join-Path $installDirectory $name) -Force
                }
            }
            Copy-Item -LiteralPath $sourceLauncher -Destination $newLauncher -Force
            Move-Item -LiteralPath $newLauncher -Destination $targetLauncher -Force
        }
        catch {
            $reason = $_.Exception.Message
            Remove-Item -LiteralPath $newLauncher -Force -ErrorAction SilentlyContinue
            if (Test-Path -LiteralPath $targetLib) { Remove-Item -LiteralPath $targetLib -Recurse -Force -ErrorAction SilentlyContinue }
            if ($hadLib -and (Test-Path -LiteralPath $oldLib)) { Move-Item -LiteralPath $oldLib -Destination $targetLib -ErrorAction SilentlyContinue }
            throw "autopilot installer: cannot write the install in $installDirectory. The old install is back. $reason"
        }
        if ($hadLib) { Remove-Item -LiteralPath $oldLib -Recurse -Force -ErrorAction SilentlyContinue }

        if ($env:AUTOPILOT_NO_PATH_UPDATE -ne "1") {
            $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
            $pathEntries = @($userPath -split ";" | Where-Object { $_ })
            if ($pathEntries -notcontains $installDirectory) {
                [Environment]::SetEnvironmentVariable("Path", (@($pathEntries) + $installDirectory) -join ";", "User")
                $env:Path = "$env:Path;$installDirectory"
            }
        }

        Write-Host "Installed $tag to $installDirectory"
        Write-Host "Open a new terminal, then run: autopilot --version"
    }
    finally {
        if (Test-Path -LiteralPath $temporaryDirectory) {
            Remove-Item -LiteralPath $temporaryDirectory -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
}
