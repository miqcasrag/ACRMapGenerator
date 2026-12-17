<#
  Windows / Linux differences of the build and install scripts (dot-source this file).

  On Linux the game runs through Steam's Proton: its files are the Windows build's, in a Steam library folder, and the
  tools (retoc, acr-mappings, acr-additive, acr-ref) are native Linux builds without the .exe suffix. On Windows every
  function here does what the scripts did before.
#>

# Tool file names: retoc.exe on Windows, retoc elsewhere.
$script:ExeSuffix = if ($IsWindows) { '.exe' } else { '' }

# The game in the default Steam library: the scripts' default when neither -Game nor ACR_GAME_DIR is given.
function Get-DefaultGameDir {
    if ($IsWindows) { return 'C:\Program Files (x86)\Steam\steamapps\common\Assetto Corsa Rally' }
    $rel = 'steamapps/common/Assetto Corsa Rally'
    $roots = "$HOME/.local/share/Steam", "$HOME/.steam/steam", "$HOME/.var/app/com.valvesoftware.Steam/.local/share/Steam"
    foreach ($r in $roots) {
        if (Test-Path (Join-Path $r $rel)) { return (Join-Path $r $rel) }
    }
    Join-Path $roots[0] $rel
}

# Whether two existing paths are on one volume, so one can hold hard links to the other's files: the drive letter on
# Windows, the device number elsewhere.
function Test-SameVolume([string]$A, [string]$B) {
    $a = (Resolve-Path $A).Path
    $b = (Resolve-Path $B).Path
    if ($IsWindows) { return (Split-Path -Qualifier $a) -eq (Split-Path -Qualifier $b) }
    $da = & stat -L -c '%d' -- $a
    $db = & stat -L -c '%d' -- $b
    $LASTEXITCODE -eq 0 -and $da -and $da -eq $db
}

# Copies what is under $Src into $Dst, subfolders included, over what $Dst already holds (robocopy /E on Windows).
function Copy-TreeContent([string]$Src, [string]$Dst) {
    New-Item -ItemType Directory -Force $Dst | Out-Null
    if ($IsWindows) {
        & robocopy $Src $Dst /E /NFL /NDL /NJH /NJS /nc /ns /np | Out-Null
        if ($LASTEXITCODE -ge 8) { throw "robocopy $Src -> $Dst failed ($LASTEXITCODE)" }
    }
    else {
        & cp -a -- (Join-Path $Src '.') $Dst
        if ($LASTEXITCODE -ne 0) { throw "cp $Src -> $Dst failed ($LASTEXITCODE)" }
    }
    $global:LASTEXITCODE = 0   # robocopy's 1-7 mean success
}

# Process names of the running game: on Linux (Proton) the Windows exe name, or the kernel's 15-character short name.
$script:GameProcessNames = if ($IsWindows) { 'acr', 'acr-Win64-Shipping' } else { 'acr', 'acr.exe', 'acr-Win64-Shipp*' }

# Runs a Python script of this folder (Linux: the menu logo drawing, which System.Drawing does only on Windows). The
# interpreter: ACRMG_PYTHON (ACR Map Generator sets its own), else python3. Returns its exit code.
function Invoke-BuilderPython([string]$Script) {
    $python = if ($env:ACRMG_PYTHON) { $env:ACRMG_PYTHON } else { 'python3' }
    & $python (Join-Path $PSScriptRoot $Script) @args | Out-Host
    $LASTEXITCODE
}
