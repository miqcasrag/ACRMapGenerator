<#
.SYNOPSIS
  (fork extension) Builds the session pak of the app's Test play (8 · Install): one stage, car, weather and start time, entered straight
  at the service park (docs/play-session.md). Nothing is put into the game here: the app links the folder into ~mods for
  the seconds the game takes to open it.

  1. tools\acr-play, built into work\bin\acr-play when its sources changed (not with ACRXS_TOOLS_READY set: an app that
     comes with the tools has put it there).
  2. The five game assets it changes, extracted from the shipped containers into work\acr\play\legacy (kept until the
     game's files change).
  3. The changed assets, packed as <Out>\zz_acrmg_play_9_P.*.

  Exit codes when the game's assets are not the ones acr-play was checked with (after a game update), no pak made:
    4  the session cannot be made with them
    5  every change still fits: it may work, and is tried with -Try
  <work>\acr\play\version.txt is what stands for the assets as they are now (-Accept takes it).

.PARAMETER Track    the DT_TracksVariants row: the full stage's or one of its variants'
.PARAMETER Car      a DT_Cars row
.PARAMETER Weather  EWeatherType: 0 clear, 1-2 clouds, 3-4 fog, 5-6 rain, 7 storm, 8-10 snow
.PARAMETER Hour     the start time, 0-24
.PARAMETER Wetness  how wet the road is at the start, 0-1
.PARAMETER Snow     how much snow lies at the start, 0-1
.PARAMETER Out      the pak's folder (made new)
.PARAMETER Accept   versions of the assets tried before and found good (version.txt), with commas between
.PARAMETER Try      make the pak from assets not checked, when every change fits
#>
param(
    [Parameter(Mandatory)][string]$Track,
    [Parameter(Mandatory)][string]$Car,
    [int]$Weather = 0,
    [string]$Hour = '12',      # strings, passed on as they are: the numbers' decimal point whatever the PC's language
    [string]$Wetness = '0',
    [string]$Snow = '0',
    [Parameter(Mandatory)][string]$Out,
    [string]$Accept = '',
    [switch]$Try,
    [string]$Game = $(if ($env:ACR_GAME_DIR) { $env:ACR_GAME_DIR } else { 'C:\Program Files (x86)\Steam\steamapps\common\Assetto Corsa Rally' }),
    [string]$Retoc
)
$ErrorActionPreference = 'Stop'
# the tools' ending: the Windows package's and dotnet publish's on Windows are .exe files; on Linux there is none
$Exe = if ($IsWindows) { '.exe' } else { '' }
$root = Split-Path $PSScriptRoot
$workRoot = if ($env:ACRXS_WORK) { $env:ACRXS_WORK } else { Join-Path $root 'work' }
. (Join-Path $root 'mods\common\vanilla.ps1')
if (-not $Retoc) { $Retoc = Join-Path $workRoot "bin/bin/retoc$Exe" }
if (-not (Test-Path $Retoc)) { throw "retoc not found at $Retoc" }
$paks = Join-Path $Game 'acr\Content\Paks'
if (-not (Test-Path (Join-Path $paks 'global.utoc'))) { throw "no ACR install at $Game (set -Game or ACR_GAME_DIR)" }
$play = Join-Path $workRoot 'acr\play'
New-Item -ItemType Directory -Force $play | Out-Null

function Run([string]$exe) {
    & $exe @args 2>&1 | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "$(Split-Path $exe -Leaf) failed ($LASTEXITCODE)" }
}

# 1. the tool
$project = Join-Path $root 'tools\acr-play'
$sources = @(Get-ChildItem $project -File | ? { $_.Extension -in '.cs', '.csproj' }) + @(Get-ChildItem (Join-Path $root 'tools\acr-ref') -File -Filter 'LegacyPackage*.cs')
$now = ($sources | Sort-Object Name | % { "$($_.Name) $((Get-FileHash $_.FullName).Hash)" }) -join "`n"
$tool = Join-Path $workRoot "bin/acr-play/acr-play$Exe"
$built = Join-Path (Split-Path $tool) 'sources.txt'
if (-not $env:ACRXS_TOOLS_READY -and (-not (Test-Path $tool) -or -not (Test-Path $built) -or (Get-Content $built -Raw) -ne $now)) {
    Write-Host 'building acr-play'
    Run dotnet publish (Join-Path $project 'AcrPlay.csproj') -c Release -o (Split-Path $tool) --nologo -v q
    Set-Content $built $now -NoNewline
}

# 2. the game's assets, as shipped (never a mod's copy)
$legacy = Join-Path $play 'legacy'
$stamp = Join-Path $play 'legacy.txt'
$containers = (Get-ChildItem $paks -File -Filter '*.utoc' | ? { $_.BaseName -match $script:VanillaContainer } | Sort-Object Name |
        % { "$($_.Name) $($_.Length) $($_.LastWriteTimeUtc.Ticks)" }) -join "`n"
if (-not (Test-Path $stamp) -or (Get-Content $stamp -Raw) -ne $containers) {
    Write-Host 'extracting the assets the session changes'
    Remove-Item $legacy -Recurse -Force -ErrorAction SilentlyContinue
    $view = Join-Path $play 'vanilla'
    try {
        New-VanillaView $Game $view | Out-Null
        Run $Retoc to-legacy --version UE5_6 --no-shaders --filter Templates/Main/FSM_UserSelection --filter Templates/Main/FSM_UserSetup `
            --filter Templates/Main/FSM_MainPCClient --filter Templates/Main/FSM_SetupRaceEventClient `
            --filter Main/Common/DT_RaceEventConfigurations (Join-Path $view 'acr\Content\Paks') $legacy
    }
    finally { Remove-Item $view -Recurse -Force -ErrorAction SilentlyContinue }   # hard links: they would keep an old game's files on the disk
    Set-Content $stamp $containers -NoNewline
}

# 3. the pak
$mod = Join-Path $play 'mod'
Remove-Item $mod, $Out -Recurse -Force -ErrorAction SilentlyContinue
if (Test-Path $Out) { throw "$Out is in use" }
$version = Join-Path $play 'version.txt'
Remove-Item $version -Force -ErrorAction SilentlyContinue
$more = @(if ($Accept) { '--accept', $Accept }) + @(if ($Try) { '--try', '1' })
& $tool session --legacy $legacy --out $mod --track $Track --car $Car --weather $Weather --hour $Hour --wetness $Wetness --snow $Snow @more 2>&1 |
    % { if ("$_" -match '^version: (\w+)$') { Set-Content $version $Matches[1] -NoNewline }; $_ } | Out-Host
if ($LASTEXITCODE -in 4, 5) { exit $LASTEXITCODE }
if ($LASTEXITCODE -ne 0) { throw "acr-play failed ($LASTEXITCODE)" }
New-Item -ItemType Directory -Force $Out | Out-Null
Run $Retoc to-zen --version UE5_6 $mod (Join-Path $Out 'zz_acrmg_play_9_P.utoc')
Remove-Item $mod -Recurse -Force
