# install.ps1's Codex functions (its block "# >>> codex") against stand-ins, as test-hooks.sh, section
# 15bis, runs install.sh's: Codex's installer (the pinned one only, with the right environment), the
# question. Then Wire-Harness where Codex is: its hook and the approval, the global AGENTS.md, no gbq rule,
# what is said, that nothing of the user's is lost. Then what the person changed between two runs: a file
# of the kit, a task, a settings.json that does not parse.
# Under pwsh on macOS and Linux, and on Windows (where the stand-in codex.exe is compiled). The real
# Codex runs them in test.yml: the Windows job (install.ps1 whole) and codex-mock (Windows).
#   pwsh -NoProfile -File .github/ci/install-ps1-codex.ps1
$ErrorActionPreference = "Stop"
$Kit = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$Win = [Environment]::OSVersion.Platform -eq "Win32NT"
$errs = $null
$ast = [Management.Automation.Language.Parser]::ParseFile((Join-Path $Kit "install.ps1"), [ref]$null, [ref]$errs)
if ($errs) { throw "install.ps1 does not parse: $errs" }
# Every function install.ps1 defines, and its Codex pins as it sets them; none of its other statements runs.
foreach ($s in $ast.EndBlock.Statements) {
    if ($s -is [Management.Automation.Language.FunctionDefinitionAst] -or
        ($s -is [Management.Automation.Language.AssignmentStatementAst] -and $s.Left.Extent.Text -like '$CODEX_*')) {
        . ([scriptblock]::Create($s.Extent.Text))
    }
}
$PinnedSha = $CODEX_INSTALLER_SHA256
$Failures = 0
function Check([bool]$Cond, [string]$What) {
    if ($Cond) { Write-Output "ok    $What" } else { Write-Output "FAIL  $What"; $script:Failures++ }
}
function Said([scriptblock]$Do) { return (& $Do 6>&1 *>&1 | Out-String) }

$T = Join-Path ([IO.Path]::GetTempPath()) ("ps1-codex-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $T | Out-Null
$Py = if ($Win) { (Get-Command python -CommandType Application | Select-Object -First 1).Source } else { (Get-Command python3 -CommandType Application | Select-Object -First 1).Source }
if (-not $Py -or $Py -like '*\WindowsApps\*') { throw "no Python on the PATH (only the Store stub?): $Py" }
# Its real path (no link, no short name): Codex names hooks.json by it, and the kit approves both when they differ.
$T = "$(& $Py -I -c 'import os, sys; print(os.path.realpath(sys.argv[1]))' $T)".Trim()
$saved = @{}
foreach ($n in "PATH", "HOME", "USERPROFILE", "LOCALAPPDATA", "VOYAGE_API_KEY", "CODEX_HOME", "CODEX_INSTALL_DIR", "BIAB_AGENTS", "BIAB_PREFERE",
               "BIAB_HARNESS", "BIAB_APP", "BRAIN_DIR", "FAKE_CODEX_CALLS", "FAKE_CODEX_VERSION", "FAKE_FEATURES_AFTER") {
    $saved[$n] = [Environment]::GetEnvironmentVariable($n, "Process")
}

# The stand-in codex: it notes its calls, says its version, and features list answers what it is told.
$FakeCodex = Join-Path $T "fake-codex.exe"
if ($Win) {
    $cs = Join-Path $T "fake-codex.cs"
    Set-Content -LiteralPath $cs -Encoding ascii -Value @'
using System; using System.IO;
class C { static int Main(string[] a) {
    string calls = Environment.GetEnvironmentVariable("FAKE_CODEX_CALLS");
    if (calls != null) File.AppendAllText(calls, "codex " + string.Join(" ", a) + " CODEX_HOME=" + Environment.GetEnvironmentVariable("CODEX_HOME") + "\n");
    if (a.Length > 0 && a[0] == "--version") { Console.WriteLine("codex-cli " + (Environment.GetEnvironmentVariable("FAKE_CODEX_VERSION") ?? "0.162.1")); return 0; }
    if (a.Length > 0 && a[0] == "features") {
        string after = Environment.GetEnvironmentVariable("FAKE_FEATURES_AFTER");
        if (!string.IsNullOrEmpty(after)) { if (File.Exists(after)) return 1; File.WriteAllText(after, "x"); }
    }
    return 0;
} }
'@
    & "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo "/out:$FakeCodex" $cs | Out-Null
    if ($LASTEXITCODE) { throw "the stand-in codex.exe did not compile" }
} else {
    Set-Content -LiteralPath $FakeCodex -Encoding ascii -Value @'
#!/bin/sh
[ -n "$FAKE_CODEX_CALLS" ] && echo "codex $* CODEX_HOME=$CODEX_HOME" >> "$FAKE_CODEX_CALLS"
case "$1" in
  --version) echo "codex-cli ${FAKE_CODEX_VERSION:-0.162.1}";;
  features) if [ -n "$FAKE_FEATURES_AFTER" ]; then [ -e "$FAKE_FEATURES_AFTER" ] && exit 1; : > "$FAKE_FEATURES_AFTER"; fi;;
esac
'@
    chmod 755 $FakeCodex
}
$Calls = Join-Path $T "calls"
$env:FAKE_CODEX_CALLS = $Calls
# The stand-in of Codex's installer: it notes its environment, puts codex.exe where the official one goes.
$Installer = Join-Path $T "installer.ps1"
Set-Content -LiteralPath $Installer -Encoding ascii -Value @"
Get-ChildItem Env: | ForEach-Object { "`$(`$_.Name)=`$(`$_.Value)" } | Set-Content -LiteralPath '$T/installer-env' -Encoding utf8
`$bin = Join-Path `$env:LOCALAPPDATA 'Programs/OpenAI/Codex/bin'
New-Item -ItemType Directory -Path `$bin -Force | Out-Null
Copy-Item -LiteralPath '$FakeCodex' -Destination (Join-Path `$bin 'codex.exe')
Write-Output 'PATH updated for future PowerShell sessions.'
"@
$InstallerSha = ([BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash([IO.File]::ReadAllBytes($Installer))) -replace '-', '').ToLowerInvariant()
function Invoke-WebRequest {
    param([string]$Uri, [string]$OutFile, [switch]$UseBasicParsing)
    $script:Downloads += @($Uri)
    if (-not $script:Serve) { throw "no network" }
    Copy-Item -LiteralPath $script:Serve -Destination $OutFile
}
function Test-Interactive { return $script:Interactive }
function Read-Host {
    param([string]$Prompt)
    $script:Asked += @($Prompt)
    $a = if ($script:Answers.Count) { $script:Answers[0] } else { "" }
    $script:Answers = @($script:Answers | Select-Object -Skip 1)
    return $a
}

# A home of its own, as install.ps1 sets one up before its Codex section runs.
function New-Home([string]$RepoDir = $Kit) {
    foreach ($n in "home", "localappdata", "after") { Remove-Item -LiteralPath (Join-Path $T $n) -Recurse -Force -ErrorAction SilentlyContinue }
    Remove-Item -LiteralPath $Calls, (Join-Path $T "installer-env") -Force -ErrorAction SilentlyContinue
    $script:H = Join-Path $T "home"
    $script:HOOKS = Join-Path $H (Join-Path ".claude" (Join-Path "hooks" "brain"))
    $script:BIN = Join-Path $H (Join-Path ".local" "bin")
    $script:CodexDir = Join-Path $H ".codex"
    $script:LOG = Join-Path $H (Join-Path ".brain-in-a-box" "install.log")
    $script:MANIFEST = Join-Path $H (Join-Path ".brain-in-a-box" "installed.json")
    $script:BACKUP = Join-Path $H (Join-Path ".brain-in-a-box" (Join-Path "backups" "test"))
    $script:BackedUp = @()
    $script:AgentsFile = Join-Path $H (Join-Path ".brain-in-a-box" "agents.json")
    $script:REPO = $RepoDir
    $script:Downloads = @(); $script:Serve = $null; $script:Asked = @(); $script:Answers = @(); $script:Interactive = $false
    $script:Agents = ""; $script:Prefere = ""; $script:Harness = ""
    $script:CODEX_INSTALLER_SHA256 = $PinnedSha
    foreach ($d in $HOOKS, $BIN, $CodexDir, (Split-Path -Parent $LOG)) { New-Item -ItemType Directory -Path $d -Force | Out-Null }
    Set-Content -LiteralPath $LOG -Value "" -Encoding utf8
    $env:HOME = $H; $env:USERPROFILE = $H
    $env:LOCALAPPDATA = Join-Path $T "localappdata"
    foreach ($n in "CODEX_HOME", "CODEX_INSTALL_DIR", "BIAB_AGENTS", "BIAB_PREFERE", "BIAB_HARNESS", "BIAB_APP", "BRAIN_DIR", "FAKE_CODEX_VERSION", "FAKE_FEATURES_AFTER") {
        Remove-Item "Env:$n" -ErrorAction SilentlyContinue
    }
}
function Put-Codex {   # what the official installer leaves: codex.exe where Find-Codex looks first
    $bin = Join-Path $env:LOCALAPPDATA (Join-Path "Programs" (Join-Path "OpenAI" (Join-Path "Codex" "bin")))
    New-Item -ItemType Directory -Path $bin -Force | Out-Null
    Copy-Item -LiteralPath $FakeCodex -Destination (Join-Path $bin "codex.exe")
}
function Calls { if (Test-Path -LiteralPath $Calls) { $c = @(Get-Content -LiteralPath $Calls); Remove-Item -LiteralPath $Calls; return ,$c } return ,@() }
function Read-Text([string]$p) { return [IO.File]::ReadAllText($p) }
function Hook-Command {   # the PowerShell form Codex runs on Windows, built by hand
    $q = { param($s) "'" + $s.Replace("'", "''") + "'" }
    return "& $(& $q $Py) $(& $q (Join-Path $HOOKS 'agent-bridge.py')) --agent codex"
}
function Trust {   # Codex's hash of that hook: normalized, keys sorted, no spaces
    $entry = '{"event_name":"session_start","hooks":[{"async":false,"command":"' + (Hook-Command).Replace('\', '\\') + '","timeout":30,"type":"command"}]}'
    return "sha256:" + ([BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash([Text.Encoding]::UTF8.GetBytes($entry))) -replace '-', '').ToLowerInvariant()
}

try {
    # The pins: the release CI tests, the same Codex as install.sh's.
    $sh = Read-Text (Join-Path $Kit "install.sh")
    Check ($CODEX_INSTALLER_URL -ceq "https://github.com/openai/codex/releases/download/rust-v$CODEX_VERSION/install.ps1" -and
           $PinnedSha -cmatch '^[0-9a-f]{64}$' -and $sh.Contains("CODEX_VERSION=$CODEX_VERSION`n")) `
          "codex installer: the release's install.ps1 of the version install.sh pins too ($CODEX_VERSION), its SHA-256 pinned"

    # Its installer: the pinned one only, never run when it does not match, with the right environment.
    New-Home; $Serve = $Installer
    $out = Said { Install-Codex }
    Check ($out -match "ne correspond pas a l'empreinte SHA-256 epinglee, rien n'est lance" -and -not (Test-Path (Join-Path $T "installer-env")) -and
           -not (Find-Codex) -and "$Downloads" -ceq $CODEX_INSTALLER_URL) "codex installer: one that is not the pinned one is downloaded from the release, never run"
    New-Home; $Serve = $Installer; $CODEX_INSTALLER_SHA256 = $InstallerSha
    $env:VOYAGE_API_KEY = "pa-canari-voyage"; $env:CODEX_INSTALL_DIR = (Join-Path $T "trap"); $env:CODEX_HOME = (Join-Path $T "other-home")
    $gnu = Join-Path $T "git-usr-bin"   # where Git's Unix tools, GNU tar among them, sit first on some PATHs
    $pathPut = $env:PATH; if ($Win) { $env:PATH = "$gnu;$env:PATH" }
    $pathBefore = "$env:Path|$env:PATH"
    $out = Said { Install-Codex }
    $ie = if (Test-Path (Join-Path $T "installer-env")) { @(Get-Content (Join-Path $T "installer-env")) } else { @() }
    Check ($ie -ccontains "CODEX_RELEASE=$CODEX_VERSION" -and $ie -ccontains "CODEX_NON_INTERACTIVE=1" -and $ie -ccontains "CODEX_HOME=$CodexDir" -and
           -not ($ie -match '^VOYAGE_API_KEY=') -and -not ($ie -match '^CODEX_INSTALL_DIR=') -and $out -match "\[OK\] Codex $([regex]::Escape($CODEX_VERSION)) installe" -and
           $out -match "son installeur a mis .* sur ton PATH \(nouveaux terminaux\)") `
          "codex installer: the pinned one runs: its release, no question, the chosen CODEX_HOME, no Voyage key nor install folder of the environment; its PATH line is said"
    $sys = [Environment]::SystemDirectory
    if ($Win) {
        # The stand-in runs under pwsh, which puts its own folder (no tar there) first as it starts; powershell.exe does not.
        $ip = @("$(@($ie | Where-Object { $_ -like 'Path=*' }) | Select-Object -First 1)" -replace '^Path=', '' -split ';' |
                Where-Object { $_ -and $_.TrimEnd('\') -ne $PSHOME.TrimEnd('\') })
        Check ($ip.Count -gt 1 -and $ip[0] -eq $sys -and $ip[1] -eq $gnu) "codex installer: Windows' own tar first on its PATH (a GNU tar ahead of it breaks the installer): $($ip[0..1] -join ';')"
    }
    Check ($env:VOYAGE_API_KEY -eq "pa-canari-voyage" -and $env:CODEX_INSTALL_DIR -eq (Join-Path $T "trap") -and $env:CODEX_HOME -eq (Join-Path $T "other-home") -and
           "$env:Path|$env:PATH" -ceq $pathBefore) "codex installer: the session's own variables are back as they were, PATH too"
    $env:PATH = $pathPut
    $Downloads = @(); $out = Said { Install-Codex }
    Check ($out -match "\[OK\] Codex deja installe \($([regex]::Escape($CODEX_VERSION))\)" -and $Downloads.Count -eq 0) "codex installer: already there, nothing downloaded"
    $env:FAKE_CODEX_VERSION = "0.150.0"; $out = Said { Install-Codex }
    Check ($out -match "\[!\]  Codex 0\.150\.0 .* est plus ancien que ce qu'il faut au kit") "codex installer: an older Codex is said, not replaced"
    New-Home; $out = Said { Install-Codex }
    Check ($out -match "telechargement impossible" -and -not (Find-Codex)) "codex installer: no network, said"
    # npm's codex.cmd (elsewhere, a codex without .exe) is not the kit's Codex: a codex.exe only.
    New-Home; $npm = Join-Path $T "npm"; New-Item -ItemType Directory -Path $npm -Force | Out-Null
    $shim = Join-Path $npm $(if ($Win) { "codex.cmd" } else { "codex" })
    Set-Content -LiteralPath $shim -Value $(if ($Win) { "@exit /b 0" } else { "#!/bin/sh" }) -Encoding ascii
    if (-not $Win) { chmod 755 $shim }
    $p = $env:PATH; $env:PATH = "$npm$([IO.Path]::PathSeparator)$p"
    try { $found = Find-Codex } finally { $env:PATH = $p }
    Check (-not $found) "codex installer: a codex.cmd on the PATH (npm's) does not count, a codex.exe only: $found"
    New-Home; $Serve = Join-Path $T "empty.ps1"; Set-Content -LiteralPath $Serve -Value "exit 0" -Encoding ascii
    $CODEX_INSTALLER_SHA256 = ([BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash([IO.File]::ReadAllBytes($Serve))) -replace '-', '').ToLowerInvariant()
    $out = Said { Install-Codex }
    Check ($out -match "Codex ne s'est pas installe") "codex installer: an installer that leaves no codex.exe, said"

    # A Codex here, chosen or not: wired with the other agents. What goes in its files in each case, engine/tests
    # says (test_codex_wire.py, test_harness.py); here, what install.ps1 passes on, and Codex asked before and after.
    function Snap { return @(Get-ChildItem -LiteralPath $CodexDir -Recurse -File -Force | Sort-Object FullName |
                             ForEach-Object { "$($_.FullName) $((Get-FileHash -LiteralPath $_.FullName).Hash)" }) -join "`n" }
    if (-not $Win) { Copy-Item -LiteralPath $FakeCodex -Destination (Join-Path $T "codex"); $env:PATH = "${T}:$env:PATH" }   # where wire.py looks there
    $mine = @{ "hooks.json" = '{"x": 1, "hooks": {"Stop": [{"matcher": "", "hooks": [{"type": "command", "command": "mine.cmd"}]}]}}'
               "config.toml" = "# mine`nmodel = `"gpt-x`"`n[sandbox_workspace_write]`nnetwork_access = false`n"; "AGENTS.md" = "My own rules.`n" }
    function New-CodexHome { New-Home; Put-Codex; foreach ($n in $mine.Keys) { [IO.File]::WriteAllText((Join-Path $CodexDir $n), $mine[$n]) } }
    New-CodexHome; $out = Said { Wire-Harness }; $c = Calls
    $d = Read-Text (Join-Path $CodexDir "hooks.json") | ConvertFrom-Json
    $h = @($d.hooks.SessionStart.hooks)
    Check ($d.x -eq 1 -and $d.hooks.Stop[0].hooks[0].command -eq "mine.cmd" -and $h.Count -eq 1 -and
           "$($h[0].type)|$($h[0].command)|$($h[0].commandWindows)|$($h[0].timeout)" -ceq "command|$(Hook-Command)||30") `
          "codex hooks.json: the user's hooks and keys kept, and one hook of the kit's: & '<python.exe>' '<agent-bridge.py>' --agent codex, 30 s: $($h.command)"
    $toml = Read-Text (Join-Path $CodexDir "config.toml")
    $place = (Join-Path $CodexDir "hooks.json").Replace('\', '\\') + ":session_start:0:0"
    Check ($toml.StartsWith($mine["config.toml"]) -and $toml.EndsWith("`n[hooks.state.`"$place`"]`ntrusted_hash = `"$(Trust)`"`n") -and
           ([regex]::Matches($toml, "trusted_hash")).Count -eq 1) "codex approval: the user's config.toml kept above one table, at the hook's place, with the hash of its line"
    $text = Read-Text (Join-Path $CodexDir "AGENTS.md")
    Check ($text.StartsWith($mine["AGENTS.md"]) -and ([regex]::Matches($text, "<!-- brain-in-a-box -->")).Count -eq 1 -and $text.Contains("Codex does not load ``CLAUDE.md`` files.") -and
           $text.Contains('`gbq query "')) "codex AGENTS.md: the user's text kept, the kit's block once, gbq by its name alone"
    Check (-not (Test-Path -LiteralPath (Join-Path $CodexDir "rules"))) "codex rules: none on Windows (gbq.cmd goes through cmd.exe, which reads the & of its arguments again): Codex asks before each search"
    Check ($out -match "=== Ton cerveau dans les autres agents trouves ici ===" -and $out -match "\[OK\] Codex : ton cerveau y est branche, son hook approuve pour toi ; /hooks dans Codex" -and
           $out -notmatch '[^\x00-\x7F]' -and @($c | Where-Object { $_ -ceq "codex features list CODEX_HOME=$CodexDir" }).Count -eq 2) `
          "codex: said on screen, in ASCII as install.ps1's own lines, once Codex could read its settings before and after"
    $was = Snap; $out = Said { Wire-Harness }
    Check ((Snap) -ceq $was -and $out -match "\[OK\] Codex : recoit deja ton cerveau") "codex: a second run writes nothing, and says so"
    $bad = @()
    foreach ($when in "after", "before") {
        New-CodexHome; $env:FAKE_FEATURES_AFTER = Join-Path $T "after"; $was = Snap
        if ($when -eq "before") { New-Item -ItemType File -Path $env:FAKE_FEATURES_AFTER | Out-Null }
        $out = Said { Wire-Harness }
        if ((Snap) -cne $was -or $out -notmatch "\[!\]  Codex : pas branche : le kit ne peut pas ajouter son approbation a ~[\\/]\.codex[\\/]config\.toml tel qu'il est\. Rien n'a ete change") { $bad += $when }
    }
    Check ($bad.Count -eq 0) "codex approval: a config.toml Codex refuses once the kit's table is in it, or before: every file as it was, to the byte, and that is said: $bad"
    New-CodexHome; $Harness = "codx"; $was = Snap; $out = Said { Wire-Harness }
    Check ((Snap) -ceq $was -and $out -match "\[!\]  -Harness \(ou BIAB_HARNESS\) prend auto, none, ou des noms parmi hermes, opencode, gemini, antigravity, codex : aucun autre agent branche") `
          "-Harness: a name it does not know: nothing wired, the names said"

    # The question: a new install at a console, nothing chosen, where Codex can be chosen.
    $open = Join-Path $T "kit-open"
    New-Item -ItemType Directory -Path (Join-Path $open (Join-Path "engine" "hooks")) -Force | Out-Null
    $gate = Read-Text (Join-Path $Kit (Join-Path "engine" (Join-Path "hooks" "_agents.py")))
    # Whatever the gate says (closed today, open on some systems once a change opens them).
    Check (([regex]::Matches($gate, '(?m)^CODEX_OUVERT = frozenset\(.*\)\r?$')).Count -eq 1) "codex question: the gate's line, opened in the copy"
    [IO.File]::WriteAllText((Join-Path $open (Join-Path "engine" (Join-Path "hooks" "_agents.py"))), ($gate -replace '(?m)^CODEX_OUVERT = frozenset\(.*\)(?=\r?$)', 'CODEX_OUVERT = frozenset({"darwin", "linux", "windows"})'))
    function Ask([string[]]$Given, [string]$RepoDir = $open) {
        New-Home $RepoDir; $script:Interactive = $true; $script:Answers = $Given
        $null = Said { Ask-Agents }
        return "$Agents/$Prefere/$($Asked.Count)"
    }
    $bad = @()
    if ((Ask @("n")) -ne "claude//1") { $bad += "no" }
    if ((Ask @("o", "n")) -ne "codex//2") { $bad += "codex" }
    if ((Ask @("oui", "y", "o")) -ne "claude,codex/codex/3") { $bad += "both-codex" }
    if ((Ask @("y", "yes", "")) -ne "claude,codex/claude/3") { $bad += "both-claude" }
    if ((Ask @("")) -ne "claude//1") { $bad += "enter" }
    Check ($bad.Count -eq 0) "codex question: a new install where Codex can be chosen asks: Claude alone (Enter), Codex, both and who writes the evening summary: $bad"
    $bad = @()
    if ((Ask @("o") $Kit) -ne "//0") { $bad += "closed" }   # the gate as it is in the repository
    New-Home $open; $Answers = @("o"); $Interactive = $false; $null = Said { Ask-Agents }; if ($Asked.Count) { $bad += "no-console" }
    foreach ($there in $MANIFEST, (Join-Path $HOOKS "correction-detector.py"), $AgentsFile) {
        New-Home $open; $Interactive = $true; $Answers = @("o"); Set-Content -LiteralPath $there -Value "{}"
        $null = Said { Ask-Agents }; if ($Asked.Count) { $bad += (Split-Path -Leaf $there) }
    }
    New-Home $open; $Interactive = $true; $Answers = @("o"); $env:BIAB_AGENTS = "claude"; $null = Said { Ask-Agents }; if ($Asked.Count) { $bad += "BIAB_AGENTS" }
    New-Home $open; $Interactive = $true; $Answers = @("o"); $Agents = "claude"; $null = Said { Ask-Agents }; if ($Asked.Count) { $bad += "-Agents" }
    Check ($bad.Count -eq 0) "codex question: never asked where Codex is closed, without a console, over an install from before, an agents.json or a choice given: $bad"

    # A file of the kit: its new version is put in place, and a copy is kept only of what the person had changed.
    New-Home; $f = Join-Path $HOOKS "x.py"; $ascii = [Text.Encoding]::ASCII
    Place-File $f $ascii.GetBytes("one"); Place-File $f $ascii.GetBytes("two")
    $quiet = $BackedUp.Count -eq 0 -and -not (Test-Path -LiteralPath $BACKUP)
    [IO.File]::WriteAllText($f, "mine"); Place-File $f $ascii.GetBytes("three")
    Check ($quiet -and (Read-Text $f) -eq "three" -and "$BackedUp" -eq $f -and (Read-Text (Join-Path $BACKUP (Join-Path "brain" "x.py"))) -eq "mine") `
          "files: the kit's own replaced without a copy, one the person had changed copied first"

    # A task deleted, or disabled, since the last run.
    function Get-ScheduledTask { [CmdletBinding()] param($TaskName) if ($script:Tasks.Contains($TaskName)) { [pscustomobject]@{ State = $script:Tasks[$TaskName] } } }
    function Register-ScheduledTask { [CmdletBinding()] param($TaskName, $Action, $Trigger, $Settings, $Principal, $User, [switch]$Force) $script:Tasks[$TaskName] = "Ready" }
    function New-ScheduledTaskAction { [CmdletBinding()] param($Execute, $Argument) }
    function New-ScheduledTaskSettingsSet { [CmdletBinding()] param([switch]$StartWhenAvailable, [switch]$AllowStartIfOnBatteries, [switch]$DontStopIfGoingOnBatteries, $ExecutionTimeLimit) }
    function New-ScheduledTaskPrincipal { [CmdletBinding()] param($UserId, $LogonType, $RunLevel) }
    New-Home; $Tasks = @{}; $agentsArg = ""; $ChosenAgents = "claude"; $bad = @()
    $null = Said { Register-BrainTask "BrainNightly" "x" "y" $null }
    if ($Tasks["BrainNightly"] -ne "Ready") { $bad += "first" }
    foreach ($off in "", "Disabled") {
        if ($off) { $Tasks["BrainNightly"] = $off } else { $Tasks.Remove("BrainNightly") }
        $out = Said { Register-BrainTask "BrainNightly" "x" "y" $null }
        if ($Tasks["BrainNightly"] -eq "Ready" -or $out -notmatch "BrainNightly : tu l'as retiree, laissee ainsi \(pour la remettre : \`$env:BIAB_AGENTS='claude'; irm https://\S+/install\.ps1 \| iex\)") { $bad += "off:$off" }
    }
    $agentsArg = "claude"; $null = Said { Register-BrainTask "BrainNightly" "x" "y" $null }
    if ($Tasks["BrainNightly"] -ne "Ready") { $bad += "named" }
    Check ($bad.Count -eq 0) "tasks: one the person deleted or disabled is left so, and that is said; naming the agents puts it back: $bad"

    # A settings.json that does not parse: nothing else changes in ~\.claude.
    $ps1 = Read-Text (Join-Path $Kit "install.ps1"); $at = $ps1.LastIndexOf('if ($WithClaude) {', $ps1.IndexOf('# 5. settings.json'))
    $claudeSteps = [scriptblock]::Create($ps1.Substring($at, $ps1.IndexOf('# 6ter. Codex') - $at))
    $WithClaude = $true; $ClaudeBefore = ""; $bad = @()
    foreach ($text in "{}", '{"hooks": ') {
        New-Home; $set = Join-Path $H (Join-Path ".claude" "settings.json"); $md = Join-Path $H (Join-Path ".claude" "CLAUDE.md")
        [IO.File]::WriteAllText($set, $text); $out = Said { . $claudeSteps }
        $all = $out -match "CLAUDE\.md global" -and $out -match "Skills Claude Code" -and (Test-Path -LiteralPath $md)
        $none = $out -match "NON cables" -and $out -notmatch "CLAUDE\.md global|Skills Claude Code" -and -not (Test-Path -LiteralPath $md) -and (Read-Text $set) -eq $text
        if (-not $(if ($text -eq "{}") { $all } else { $none })) { $bad += $text }
    }
    Check ($bad.Count -eq 0) "settings.json: one that does not parse is left alone, and so are CLAUDE.md and the skills: $bad"
} finally {
    foreach ($n in $saved.Keys) { if ($null -eq $saved[$n]) { Remove-Item "Env:$n" -ErrorAction SilentlyContinue } else { Set-Item "Env:$n" $saved[$n] } }
    Remove-Item -LiteralPath $T -Recurse -Force -ErrorAction SilentlyContinue
}
Write-Output ""
Write-Output "$Failures failure(s)"
if ($Failures) { exit 1 }
