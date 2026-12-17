<#
  What a tool's exit code means, where the code alone does not say (dot-source this file; fork extension, #292).
#>

# Text to put after "<exe> failed (<code>)"; empty when there is nothing to add.
function Get-ExitHint([string]$Exe, [int]$Code) {
    if ($Code -ne -1073741795) { return '' }   # 0xC000001D, illegal instruction
    $hint = "`n$(Split-Path $Exe -Leaf) crashed on an illegal instruction (0xC000001D)."
    # the tools check their Oodle library before they load it (OodleFile.cs); .kept: it was not the right one
    $dir = Split-Path $Exe
    $oodle = if ($dir) { Join-Path $dir 'oodle-data-shared.dll' }
    if ($oodle -and (Test-Path "$oodle.kept")) {
        return "$hint Its Oodle library may be damaged: delete this file and try again with internet on, it is downloaded again:`n  $oodle"
    }
    # an old CPU is given another Oodle library (OodleFile.cs, #328); one stopping here anyway is worth knowing
    "$hint The CPU was given an instruction it does not have. If it stops at the same place each time, please report it with your CPU model. If not, the CPU or the RAM may be unstable: turn off any overclock, undervolt and XMP/EXPO."
}
