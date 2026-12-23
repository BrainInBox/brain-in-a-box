# Claude alone, install.ps1 says and does what master's does. Both re-run over the install in place,
# master's first, then this one's: on screen the same lines, in install.log the same commands, on disk
# the same files, but for the kit's copies of the sources this change touches (each run puts its own
# version back) and their hashes in installed.json. This one's run leaves everything as it found it, the
# user's own Codex included (~\.codex, which the first install gave the brain), and nothing goes into
# ~\.agents. What the change adds (a source or a skill master has not) is the one more thing on screen: the
# lines that name it, each one there; its files, left by master's run, stay as this one put them. A skill
# master has too and this change edits: its files differ, and the skills' manifest.
# Used by test.yml (job windows), without agents.json and with Claude chosen, from the repository's root:
#   & .github/ci/same-as-master.ps1
$ErrorActionPreference = "Stop"
$H = $env:USERPROFILE
$Mine = (Resolve-Path .).Path
$T = Join-Path $env:RUNNER_TEMP "vs-master"
if (-not (Test-Path -LiteralPath "$T\master\install.ps1")) {
    New-Item -ItemType Directory $T -Force | Out-Null
    git fetch -q --depth 1 origin master
    if ($LASTEXITCODE) { throw "git fetch of master failed" }
    git archive --format=zip -o "$T\master.zip" FETCH_HEAD
    if ($LASTEXITCODE) { throw "git archive of master failed" }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::ExtractToDirectory("$T\master.zip", "$T\master")
}
$Log = "$H\.brain-in-a-box\install.log"
$Kit = "$H\.brain-in-a-box\kit.json"   # names the copy that ran last
$Settings = "$H\.claude\settings.json"
# What the kit installs, apart from gbrain's own state and the search index, which every run rebuilds.
function Snap {
    $m = [ordered]@{}
    foreach ($r in "$H\.claude", "$H\.brain-in-a-box", "$H\.local\bin", "$H\.codex", "$H\.agents", "$H\Documents\Brain") {
        if (-not (Test-Path -LiteralPath $r)) { continue }
        Get-ChildItem -LiteralPath $r -Recurse -File -Force | Where-Object {
            $_.FullName -notlike "$H\.brain-in-a-box\backups\*" -and $_.FullName -ne $Log -and $_.FullName -ne $Kit -and $_.FullName -notlike "$H\Documents\Brain\.git\*" -and
            $_.FullName -notlike "$Settings.bak-*"
        } | Sort-Object FullName | ForEach-Object { $m[$_.FullName] = (Get-FileHash -LiteralPath $_.FullName).Hash }
    }
    foreach ($f in Get-ChildItem -LiteralPath "$H\.brain-search" -File -Filter *.py) { $m[$f.FullName] = (Get-FileHash -LiteralPath $f.FullName).Hash }
    foreach ($t in Get-ScheduledTask -TaskName BrainNightly, BrainReflection -ErrorAction SilentlyContinue) {
        $m["task $($t.TaskName)"] = "$($t.Actions.Execute) $($t.Actions.Arguments)"
    }
    return $m
}
function Run([string]$Repo) {
    $from = (Get-Item -LiteralPath $Log).Length
    $out = (powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$Repo\install.ps1" 2>&1 | Out-String)
    if ($LASTEXITCODE) { Write-Host $out; throw "install.ps1 of $Repo failed ($LASTEXITCODE)" }
    $all = [IO.File]::ReadAllBytes($Log)
    # Not $log: PowerShell's names ignore case, and Snap, called from here, would read it as $Log.
    $added = [Text.Encoding]::UTF8.GetString($all, [int]$from, $all.Length - [int]$from)
    $norm = { param($s) ($s.Replace($Repo, "<kit>") -replace '\d{4}-\d\d-\d\d \d\d:\d\d:\d\d', '<date>') -replace 'backups\\\d{8}-\d{6}', 'backups\<date>' }
    return @{ Out = (& $norm $out); Calls = @((& $norm $added) -split "`r?`n" | Where-Object { $_ -like '> *' }) -join "`n"; Snap = (Snap) }
}
function Differ($a, $b) { return @(@($a.Keys) + @($b.Keys) | Sort-Object -Unique | Where-Object { $a[$_] -ne $b[$_] }) }

$backups = @(Get-ChildItem -LiteralPath "$H\.brain-in-a-box\backups" -Directory -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName })
$before = Snap
$m = Run "$T\master"
$b = Run $Mine
# The sources this change touches, among those install.ps1 copies next to the hooks, and into ~\.brain-search:
# those master has too and this change alters, and those it adds.
$touched = @(); $added = @()
$nightly = @("windows-nightly.py") + @(if ((Get-Content -Raw "$T\master\install.ps1").Contains("gbrain-sync-vault.py")) { "gbrain-sync-vault.py" })   # until master's puts it there
foreach ($f in @(Get-ChildItem "$Mine\engine\hooks" -Filter *.py -File) + @($nightly | ForEach-Object { Get-Item "$Mine\engine\nightly\$_" }) +
               @(Get-ChildItem "$Mine\engine\search" -Filter *.py -File)) {
    $theirs = Join-Path "$T\master" ($f.FullName.Substring($Mine.Length + 1))
    $copy = if ($f.Directory.Name -eq "search") { "$H\.brain-search\$($f.Name)" } else { "$H\.claude\hooks\brain\$($f.Name)" }
    if (-not (Test-Path -LiteralPath $theirs)) { $added += $copy }
    elseif ((Get-FileHash $theirs).Hash -ne (Get-FileHash $f.FullName).Hash) { $touched += $copy }
}
# What the night runs for the agents that come later: the same, among what master copies there.
$forTheNight = [regex]::Match((Get-Content -Raw "$T\master\install.ps1"), 'foreach \(\$n in "harness\\wire\.py"[^)]*\)').Value
foreach ($m1 in [regex]::Matches($forTheNight, '"([^"]+)"')) {
    $n = $m1.Groups[1].Value
    if ((Get-FileHash "$T\master\engine\$n").Hash -ne (Get-FileHash "$Mine\engine\$n").Hash) { $touched += "$H\.claude\hooks\brain\$n" }
}
$newSkills = @(Get-ChildItem "$Mine\skills" -Directory | Where-Object { -not (Test-Path -LiteralPath "$T\master\skills\$($_.Name)") } | ForEach-Object { $_.Name })
# Master's skills name the kit's programs by their path, this change's by their name alone, which PowerShell
# runs (_kit.py, typed): those that name one differ too, until master does it.
$byPath = -not (Select-String -LiteralPath "$T\master\engine\hooks\_kit.py" -SimpleMatch 'def typed' -Quiet -ErrorAction SilentlyContinue)
$editedSkills = @(foreach ($f in Get-ChildItem "$Mine\skills" -Recurse -File) {
    $theirs = Join-Path "$T\master" ($f.FullName.Substring($Mine.Length + 1))
    if ((Test-Path -LiteralPath $theirs) -and ((Get-FileHash $theirs).Hash -ne (Get-FileHash $f.FullName).Hash -or
        ($byPath -and (Select-String -LiteralPath $f.FullName -SimpleMatch '~/.local/bin/' -Quiet)))) {
        "$H\.claude\skills\" + $f.FullName.Substring("$Mine\skills\".Length)
    }
})
Write-Host "the kit's copies this change touches: $($touched -join ', '); adds: $(@($added) + @($newSkills) -join ', ')"
# The lines that name what it adds: the launcher of a source it adds ("[OK] <name> installe (..."), and
# install_skills.py's line for a skill it adds: each one must be there.
# Those with no launcher (the agents call them) have no line. The proof has its two, until master has it.
$proofLines = @(if (-not (Get-Content -Raw "$T\master\install.ps1").Contains("engine\bin\brain-verify")) {
    '^=== Preuve : la memoire repond ===$', '^\s*\[OK\] la memoire repond : '
})
# The user's own Codex: what is said of it, until master wires it too. A master that names the agents it
# cannot wire has the title already.
$codexLines = @(if (-not (Select-String -Path "$T\master\engine\harness\wire.py" -SimpleMatch 'def codex(' -Quiet)) {
    if (-not (Get-Content -Raw "$T\master\engine\hooks\_agents.py").Contains("PAS_ENCORE")) { '^=== Ton cerveau dans les autres agents trouves ici ===$' }
    '^\s*\[OK\] Codex : recoit deja ton cerveau$', '^\s*\[OK\] Chaque agent qui recoit ton cerveau recoit '
})
# What Claude Code may read without asking: a line, until master gives it.
$readLines = @(if (-not (Select-String -LiteralPath "$T\master\engine\claude\wire.py" -SimpleMatch '"reads"' -Quiet -ErrorAction SilentlyContinue)) {
    '^\s*\[OK\] Claude Code lit tes notes sans demander'
})
$skillLines = @(foreach ($n in $newSkills) { '^\s*(installed|up to date) +' + [regex]::Escape($n) + '\s*$' })
$addedLines = @(foreach ($n in @($added | ForEach-Object { [IO.Path]::GetFileNameWithoutExtension($_) } | Where-Object { -not $_.StartsWith("_") -and (Test-Path -LiteralPath "$H\.local\bin\$_.cmd") })) {
    '^\s*\[OK\] ' + [regex]::Escape($n) + ' installe \('
}) + $skillLines + $proofLines + $codexLines + $readLines
# What master's own merge of settings.json printed under the [OK] that says it: one line, gone with it.
$goneLines = @(if ((Get-Content -Raw "$T\master\install.ps1").Contains('print("ok settings.json (unchanged)")')) { '^ok settings\.json( \(unchanged\))?$' })
# Until master leaves them out too, its run wires again the two hooks nothing reads, and this one's takes them
# out: settings.json is written each time, a copy beside it.
$unwired = (Get-Content -Raw "$T\master\install.ps1").Contains('"session-logger.py", "session-indexer.py"')
# Say puts a blank line before a title. Master backs up every file it replaces and says so ; this change, only
# those the person had adapted: none here. How to open Obsidian is said otherwise, until master says it so. What
# brain_search says of its own index is not the installer's, nor whether test.yml's stand-in for Voyage still runs.
# The agents seen but not wired are not the same ones, as long as Codex is among master's.
$other = '^\d+ fichier\(s\) remplace\(s\) par leur nouvelle version|^L''ancienne version de chacun est dans ' +
  '|^(\[brain_search\] index|\{"status": "ok", "count")|la recherche par le sens est en panne| : vu ici, pas branche : '
$lines = { param($s) @($s.Replace("ouvre-le, ton cerveau y est. Sinon : ", "ouvre-le, ") -replace ' \(version d''avant : [^)]*\)', '' -split "`r?`n" | Where-Object { $_.Trim() -and $_ -notmatch $other }) }
$bLines = & $lines $b.Out
foreach ($p in $addedLines) {
    if (-not @($bLines | Where-Object { $_ -cmatch $p }).Count) { throw "Claude alone: install.ps1 does not say what this change adds ($p)" }
}
$bKept = @($bLines | Where-Object { $l = $_; -not @($addedLines | Where-Object { $l -cmatch $_ }).Count })
$mKept = @((& $lines $m.Out) | Where-Object { $l = $_; -not @($goneLines | Where-Object { $l -cmatch $_ }).Count })
if (($mKept -join "`n") -cne ($bKept -join "`n")) {
    Compare-Object $mKept $bKept | Format-Table -AutoSize -Wrap | Out-String -Width 400 | Write-Host
    throw "Claude alone: install.ps1 does not say what master's says (<= master, => this change)"
}
# What gbrain is told before it reads the notes, never to write in them: three commands, until master gives them.
$calls = @($b.Calls -split "`n")
if (-not (Get-Content -Raw "$T\master\install.ps1").Contains("mirror-readonly")) {
    $told = @($calls | Where-Object { $_ -cmatch '^> gbrain\.exe (sources mirror-readonly vault|config set cycle\.(lint_fix|propose_takes\.enabled) false)$' })
    if ($told.Count -ne 3) { throw "Claude alone: install.ps1 does not tell gbrain to only read the notes ($($told.Count) commands of 3)" }
    $calls = @($calls | Where-Object { $told -cnotcontains $_ })
}
if ($m.Calls -cne ($calls -join "`n")) {
    Compare-Object ($m.Calls -split "`n") $calls | Format-Table -AutoSize -Wrap | Out-String -Width 400 | Write-Host
    throw "Claude alone: install.ps1 does not run what master's runs (install.log)"
}
$again = Differ $before $b.Snap
if ($again.Count) { throw "Claude alone: this change's run did not leave the install as it found it: $($again -join ', ')" }
$apart = Differ $m.Snap $b.Snap
$want = @($touched | Where-Object { Test-Path -LiteralPath $_ }) + @(if ($touched.Count) { "$H\.brain-in-a-box\installed.json" }) +
        $editedSkills + @(if ($editedSkills.Count) { "$H\.brain-in-a-box\skills.json" }) + @(if ($unwired) { $Settings })
# The reflection's task starts pythonw.exe (no black window at 12:00 and 23:00), master's python.exe: the one
# difference of its own a change may make, said here, until master starts it so too.
if ((Get-Content -Raw "$T\master\install.ps1").Contains('Register-BrainTask "BrainReflection" $Py ') -and $m.Snap["task BrainReflection"] -ne $b.Snap["task BrainReflection"]) {
    if ($b.Snap["task BrainReflection"] -ne ($m.Snap["task BrainReflection"] -replace '\\python\.exe ', '\pythonw.exe ')) {
        throw "Claude alone: BrainReflection starts $($b.Snap['task BrainReflection']), master's $($m.Snap['task BrainReflection'])"
    }
    $want += "task BrainReflection"
}
# gbq's two launchers start Python with -I, as controle's do; master's without it, until it has this change.
if (-not (Get-Content -Raw "$T\master\install.ps1").Contains('-I `"$(To-CmdPath "$BSDIR\gbq.py")')) {
    $want += "$H\.local\bin\gbq.cmd", "$H\.local\bin\gbq"
}
if ((($apart | Sort-Object) -join "`n") -cne (($want | Sort-Object) -join "`n")) {
    throw "Claude alone: master's files and this change's differ in $($apart -join ', '), not just in $($want -join ', ')"
}
# What it adds, copied by the install before these two runs: there, and master's run left it as it was.
foreach ($a in @($added) + @($newSkills | ForEach-Object { "$H\.claude\skills\$_\SKILL.md" })) {
    if (-not $b.Snap.Contains($a) -or $m.Snap[$a] -cne $b.Snap[$a]) { throw "Claude alone: $a is not in place, or master's run changed it" }
}
Write-Host "Claude alone: the same lines on screen but the $($addedLines.Count) naming what it adds, the same $($calls.Count) commands in install.log, the same $($b.Snap.Count) files but the $($touched.Count) touched"
if (Test-Path -LiteralPath "$H\.agents") { throw "Claude alone wrote ~\.agents" }
# These two runs' backups go: later steps count the ones they expect.
Get-ChildItem -LiteralPath "$H\.brain-in-a-box\backups" -Directory -ErrorAction SilentlyContinue | Where-Object { $backups -notcontains $_.FullName } |
    Remove-Item -Recurse -Force
