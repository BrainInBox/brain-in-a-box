# install.ps1's stops, against stand-ins: each says its cause to the app (BIAB_ARRET=<cause>, the line
# before it stops, which the app turns into one sentence that says what to do), the cause of a missing
# Python is the one someone can act on (no winget, a company rule, a proxy, an antivirus, the network);
# winget's install for all accounts only on an administrator's account (a standard one would be asked a
# password it does not have); Bun installed even without Git; a brain in Postgres never left for an empty one;
# a Documents an antivirus closes sends a new brain to the profile's folder; a proxy offered the Windows login;
# the PC kept awake, and let go on any stop.
# Under pwsh on macOS, Linux and Windows; install.ps1 whole runs in test.yml.
#   pwsh -NoProfile -File .github/ci/install-ps1-arrets.ps1
$ErrorActionPreference = "Stop"
$Kit = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$Win = [Environment]::OSVersion.Platform -eq "Win32NT"
$errs = $null
$ast = [Management.Automation.Language.Parser]::ParseFile((Join-Path $Kit "install.ps1"), [ref]$null, [ref]$errs)
if ($errs) { throw "install.ps1 does not parse: $errs" }
foreach ($s in $ast.EndBlock.Statements) {
    if ($s -is [Management.Automation.Language.FunctionDefinitionAst] -or
        ($s -is [Management.Automation.Language.AssignmentStatementAst] -and $s.Left.Extent.Text -clike '$WINGET_*') -or
        ($s -is [Management.Automation.Language.AssignmentStatementAst] -and $s.Left.Extent.Text -clike '$OFFICIAL_*')) {
        . ([scriptblock]::Create($s.Extent.Text))
    }
}
$ps1 = [IO.File]::ReadAllText((Join-Path $Kit "install.ps1"))
$Failures = 0
function Check([bool]$Cond, [string]$What) {
    if ($Cond) { Write-Output "ok    $What" } else { Write-Output "FAIL  $What"; $script:Failures++ }
}
function Said([scriptblock]$Do) { return (& $Do 6>&1 *>&1 | Out-String) }
# What it says, all of it, even when it stops: what stopped it in $Thrown.
function Try-Said([scriptblock]$Do) {
    $script:Thrown = ""
    return (& { try { & $Do } catch { $script:Thrown = "$_" } } 6>&1 *>&1 | Out-String)
}
function Has([string]$Name) { return [bool](Get-Command $Name -CommandType Function -ErrorAction SilentlyContinue) }

$T = Join-Path ([IO.Path]::GetTempPath()) ("ps1-arrets-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $T | Out-Null
$saved = @{}
foreach ($n in "TEMP", "TMP", "BRAIN_DIR") { $saved[$n] = [Environment]::GetEnvironmentVariable($n, "Process") }

# The stand-ins, as install-ps1-secours.ps1 has them: winget answers from a list of codes, the download serves a
# file or fails, the installer starts or Windows refuses it, the account is an administrator's or not.
function winget {
    $script:WingetCalls += , ($args -join " ")
    if ($script:WingetExe) { & $script:WingetExe @args; return }
    $c = if ($script:WingetCodes.Count) { $script:WingetCodes[0] } else { 0 }
    $script:WingetCodes = @($script:WingetCodes | Select-Object -Skip 1)
    $global:LASTEXITCODE = $c
}
function Get-Winget { if ($script:WingetThere) { return "winget" } }
function Invoke-WebRequest {
    [CmdletBinding()]
    param([string]$Uri, [string]$OutFile, [switch]$UseBasicParsing)
    if (-not $script:Serve) { throw "no network" }
    Copy-Item -LiteralPath $script:Serve -Destination $OutFile
}
function Start-Process {
    [CmdletBinding()]
    param([string]$FilePath, [string[]]$ArgumentList, [switch]$Wait, [switch]$PassThru)
    # What Start-Process throws when Windows refuses to start a program: Windows' sentence, in Windows' language
    # (StartProcessCommand keeps only that); or its code in an inner exception.
    if ($script:Refused -is [string]) { throw [InvalidOperationException]::new("This command cannot be run due to the error: $($script:Refused)") }
    if ($script:Refused) { throw [InvalidOperationException]::new("This command cannot be run", [ComponentModel.Win32Exception]::new($script:Refused)) }
    return [pscustomobject]@{ ExitCode = $script:ExitCode }
}
function Get-WinArch { return $script:Arch }
function Refresh-Path {}
function Test-Admin { return $script:Admin }
function Test-Proxy([string]$Url) { return $script:Proxy }

function New-Home {
    Remove-Item -LiteralPath (Join-Path $T "home") -Recurse -Force -ErrorAction SilentlyContinue
    $script:H = Join-Path $T "home"
    $script:LOG = Join-Path $H (Join-Path ".brain-in-a-box" "install.log")
    New-Item -ItemType Directory -Path (Split-Path -Parent $LOG) -Force | Out-Null
    Set-Content -LiteralPath $LOG -Value "" -Encoding utf8
    $script:LogOpen = $true; $script:WingetNotes = @()
    $script:WingetRepaired = $false; $script:WingetBroken = $false; $script:WingetThere = $true
    $script:WingetBlocked = $false; $script:WingetDown = $false; $script:WingetExe = $null; $script:OfficialArret = ""
    $script:WingetCalls = @(); $script:WingetCodes = @(); $script:Serve = $null; $script:Refused = 0
    $script:ExitCode = 0; $script:Arch = "x64"; $script:Admin = $false; $script:Proxy = $false
    $OFFICIAL_INSTALLERS.Python.x64 = @($PythonPin)   # the real pin: a case that needs the stand-in to run says so
    $env:TEMP = Join-Path $T "temp"; $env:TMP = $env:TEMP
}
$Fake = Join-Path $T "fake-installer.exe"
Set-Content -LiteralPath $Fake -Value "the installer" -Encoding ascii
$FakeSha = ([BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash([IO.File]::ReadAllBytes($Fake))) -replace '-', '').ToLowerInvariant()
$PythonPin = @($OFFICIAL_INSTALLERS.Python.x64)
$UserArgs = "install -e --id Python.Python.3.12 --source winget --silent --accept-package-agreements --accept-source-agreements --scope user"

# Python missing after winget and its official installer: the cause install.ps1 stops on.
function Arret-Python([scriptblock]$Setup) {
    New-Home
    . $Setup
    $null = Said { $script:got = Install-Missing "Python" "Python.Python.3.12" { $null } }
    return $(if (Has "Get-ArretPython") { Get-ArretPython } else { "(no Get-ArretPython)" })
}

try {
    # Fail says its cause, on a line of its own, before the line the user reads; then it stops.
    $out = Try-Said { Fail "Python introuvable." -Arret "winget_absent" }; $thrown = $Thrown
    $lines = @($out -split "\r?\n" | Where-Object { $_.Trim() })
    Check ($thrown -ceq "brain-in-a-box : installation arretee - Python introuvable." -and $lines.Count -ge 2 -and
           $lines[0] -ceq "BIAB_ARRET=winget_absent" -and $lines[1] -ceq "  [X]  Python introuvable.") `
          "Fail -Arret: BIAB_ARRET=<cause> first, then the sentence, then it stops: $($lines -join ' / ') ; $thrown"
    $out = Try-Said { Fail "autre chose" }
    Check ($Thrown -and $out -notmatch "BIAB_ARRET") "Fail without a cause: no BIAB_ARRET line"
    # Every stop install.ps1 makes names its cause, but the ISE's (a console, never the app).
    $fails = @([regex]::Matches($ps1, '(?m)\bFail "[^\r\n]*') | ForEach-Object { $_.Value } | Where-Object { $_ -notmatch '-Arret ' -and $_ -notmatch 'PowerShell ISE' })
    Check ($fails.Count -eq 0) "every Fail of install.ps1 names its cause (-Arret): $($fails -join ' | ')"
    $lm = $ps1.IndexOf('if ($ExecutionContext.SessionState.LanguageMode -ne "FullLanguage") {')
    $lmBlock = if ($lm -ge 0) { $ps1.Substring($lm, $ps1.IndexOf("`n}", $lm) - $lm) } else { "" }
    Check ($lmBlock.Contains('Write-Host "BIAB_ARRET=powershell_verrouille"') -and $lmBlock.IndexOf('BIAB_ARRET') -lt $lmBlock.IndexOf('throw')) `
          "a PowerShell the company locked (ConstrainedLanguage): BIAB_ARRET=powershell_verrouille before it stops"
    Check ($ps1.Contains('if (-not $Py) { Open-Log; Fail "Python introuvable.') -and $ps1.Contains('-Arret (Get-ArretPython) }')) `
          "install.ps1 stops on a missing Python with Get-ArretPython's cause"

    # Without winget, and no official installer for this Windows (32 bits): winget is what is missing.
    $a = Arret-Python { $script:WingetThere = $false; $script:Arch = "" }
    Check ($a -ceq "winget_absent" -and $WingetCalls.Count -eq 0) "no winget, no official installer: BIAB_ARRET=winget_absent ($a)"
    $a = Arret-Python { $script:WingetExe = $Fake + ".missing"; $script:Serve = $Fake; $OFFICIAL_INSTALLERS.Python.x64 = @($PythonPin[0], $FakeSha); $script:ExitCode = 1603 }
    Check ($a -ceq "winget_absent") "winget that does not start, the official installer failing: winget_absent ($a)"
    # winget blocked by the company: what to ask its IT service.
    $a = Arret-Python { $script:WingetCodes = @(-1978335174) }
    Check ($a -ceq "strategie_entreprise") "winget blocked by policy: strategie_entreprise ($a)"
    # No winget, the download fails: the network, or the company's proxy when the system has one.
    $a = Arret-Python { $script:WingetThere = $false }
    Check ($a -ceq "reseau") "no winget, python.org unreachable, no proxy: reseau ($a)"
    $a = Arret-Python { $script:WingetThere = $false; $script:Proxy = $true }
    Check ($a -ceq "proxy_entreprise") "no winget, python.org unreachable behind a proxy: proxy_entreprise ($a)"
    # Something else than the pinned installer served (a Wi-Fi portal's page, a proxy's filter): never run.
    $a = Arret-Python { $script:WingetThere = $false; $script:Serve = $Fake; $script:Proxy = $true }
    Check ($a -ceq "proxy_entreprise") "a page instead of the installer, behind a proxy: proxy_entreprise ($a)"
    # Windows refuses to start the installer: an antivirus (225, 226), a policy (1260); or the installer refuses (1625).
    foreach ($c in @(@(225, "antivirus_bloque"), @(226, "antivirus_bloque"), @(1260, "strategie_entreprise"),
                     @("Operation did not complete successfully because the file contains a virus or potentially unwanted software.", "antivirus_bloque"),
                     @("L'operation n'a pas abouti, car le fichier contient un virus ou un logiciel potentiellement indesirable.", "antivirus_bloque"),
                     @("This program is blocked by group policy. For more information, contact your system administrator.", "strategie_entreprise"))) {
        $a = Arret-Python { $script:WingetThere = $false; $script:Serve = $Fake; $OFFICIAL_INSTALLERS.Python.x64 = @($PythonPin[0], $FakeSha); $script:Refused = $c[0] }
        Check ($a -ceq $c[1]) "the installer refused by Windows ($($c[0])): $($c[1]) ($a)"
    }
    $a = Arret-Python { $script:WingetThere = $false; $script:Serve = $Fake; $OFFICIAL_INSTALLERS.Python.x64 = @($PythonPin[0], $FakeSha); $script:ExitCode = 1625 }
    Check ($a -ceq "strategie_entreprise") "the installer forbidden by a policy (1625): strategie_entreprise ($a)"
    # winget there, Python not installed by it nor by its installer: Python itself.
    $a = Arret-Python { $script:WingetCodes = @(-1978335216); $script:Serve = $Fake; $OFFICIAL_INSTALLERS.Python.x64 = @($PythonPin[0], $FakeSha); $script:ExitCode = 1603 }
    Check ($a -ceq "python_absent") "winget and the official installer both failed: python_absent ($a)"
    $OFFICIAL_INSTALLERS.Python.x64 = $PythonPin

    # winget's package installer for all accounts: only on an administrator's account.
    New-Home; $WingetCodes = @(-1978335216, -1978335216)
    $null = Said { $script:r = Winget-Install "Python.Python.3.12" "Python" }
    Check ($WingetCalls.Count -eq 1 -and $WingetCalls[0] -ceq $UserArgs) "a standard account: winget for this user only, never a password asked: $($WingetCalls -join ' | ')"
    New-Home; $Admin = $true; $WingetCodes = @(-1978335216, 0)
    $null = Said { $script:r = Winget-Install "Python.Python.3.12" "Python" }
    Check ($r -and $WingetCalls.Count -eq 2 -and $WingetCalls[1] -ceq ($UserArgs -replace ' --scope user$', '')) "an administrator's account: the package's own installer next: $($WingetCalls -join ' | ')"
    # The real check, on this runner: an administrator on Windows (GitHub's), nobody elsewhere.
    $real = @($ast.EndBlock.Statements | Where-Object { $_ -is [Management.Automation.Language.FunctionDefinitionAst] -and $_.Name -eq "Test-Admin" })
    $isAdmin = if ($real.Count) { & ($real[0].Body.GetScriptBlock()) } else { "(no Test-Admin)" }
    Check ($isAdmin -eq $Win) "Test-Admin on this runner: $isAdmin"

    # Without Git: Bun is installed all the same, gbrain waits for Git.
    # Install-Gbrain puts Bun's folder on $env:Path: a variable of its own on macOS and Linux (names keep their case there).
    New-Home; $pathBefore = $env:PATH; $pathMixed = [Environment]::GetEnvironmentVariable("Path")
    $BUNBIN = Join-Path $T "bun-bin"; $BUN_VERSION = "1.4.4"; $Git = $null; $script:BunThere = $false; $script:Logged = @()
    function Get-BunVersion([string]$Bun) { if ($script:BunThere) { return [version]"1.4.4" } }
    function Invoke-Logged([string]$Exe, [string[]]$ArgList, [string]$Dir = "") {
        $script:Logged += , ($ArgList -join " ")
        if (($ArgList -join " ") -match 'bun\.sh/install\.ps1') { $script:BunThere = $true }
        $global:LASTEXITCODE = 0
        return 0
    }
    $out = Said { $script:r = Install-Gbrain }
    Check (-not $r -and $BunThere -and $Logged.Count -eq 1 -and $out -match "\[OK\] bun 1\.4\.4" -and $out -match "gbrain a besoin de Git") `
          "no Git: Bun installed anyway, gbrain waits for Git: $($Logged -join ' | ') ; $($out.Trim() -replace '\r?\n', ' / ')"

    # A brain kept elsewhere than in ~\.gbrain\brain.pglite (Postgres...) is never left for an empty one (`gbrain init
    # --pglite`), with a new key or none, whatever its model: a key Voyage accepts is only written there. Voyage is asked
    # about the key a brain has for a model of its own alone. In Postgres, which other computers may share, its settings
    # for the notes stay too. Each case: new key, questions to Voyage, inits, config.json.
    $start = $ps1.IndexOf('$cfg = Read-GbrainConfig'); $end = $ps1.IndexOf("# 2. Vault skeleton")
    $keyStep = [scriptblock]::Create($ps1.Substring($start, $end - $start))
    function Test-Interactive { return $false }
    function Test-VoyageKey([string]$Key, [string]$Base) { $script:Asked++; if ($Key -ceq "good") { return 200 }; return 401 }
    $Git = "git"; $BunThere = $true; $LastOut = "gbrain 0.60"
    $Py = (Get-Command $(if ($Win) { "python" } else { "python3" }) -CommandType Application | Select-Object -First 1).Source
    $GREPO = Join-Path $T "gbrain"; $GDATA = Join-Path $T "gdata"; $BrainDir = Join-Path $T "vault"
    New-Item -ItemType Directory -Path (Join-Path $GREPO ".git"), $GDATA -Force | Out-Null
    $pg = '"engine": "postgres", "database_url": "postgresql://db.example/brain"'; $old = '"embedding_model": "voyage:voyage-4", "voyage_api_key": "old"'
    $away = '"engine": "pglite", "database_path": ' + (ConvertTo-Json (Join-Path $T "notes.pglite"))
    foreach ($case in @("", 0, 1, "{}"), @("", 0, 0, "{$pg}"), @("good", 1, 0, "{$pg}"), @("", 1, 0, "{$pg, $old}"), @("good", 2, 0, "{$pg, $old}"),
                      @("good", 1, 0, "{$away}"), @("", 0, 1, '{"engine": "pglite", "embedding_model": "openai:text-embedding-3-large", "voyage_api_key": "old"}'),
                      @("", 0, 0, '{"engine": "rust"}')) {
        $key, $asks, $inits, $conf = $case
        $want = $conf | ConvertFrom-Json
        if ($key) { $want | Add-Member voyage_api_key $key -Force }
        [IO.File]::WriteAllText((Join-Path $GDATA "config.json"), $conf)
        $env:VOYAGE_API_KEY = $key; $script:Asked = 0; $script:Logged = @()
        $out = Said { . $keyStep; $script:r = Install-Gbrain }
        $did = @($Logged | Where-Object { $_ -like "init --pglite*" }).Count
        $settings = if ($conf -like "*postgres*") { 0 } else { 3 }
        $set = @($Logged | Where-Object { $_ -like "sources mirror-readonly*" -or $_ -like "config set cycle.*" }).Count
        Check ($r -and $Asked -eq $asks -and $did -eq $inits -and $set -eq $settings -and (ConvertTo-Json (Read-GbrainConfig)) -ceq (ConvertTo-Json $want)) `
              "a brain that says $conf, new key '$key': $asks question(s) to Voyage, $inits init, $settings settings: $Asked, $did, $set ; $($out.Trim() -replace '\r?\n', ' / ')"
    }
    $env:GBRAIN_DATABASE_URL = "postgresql://db.example/brain"; $script:Logged = @()
    $null = Said { . $keyStep; $script:r = Install-Gbrain }
    Check ($r -and -not ($Logged -match "mirror-readonly|config set cycle")) "a brain in Postgres that the environment names: its settings stay: $($Logged -join ' | ')"
    Remove-Item Env:VOYAGE_API_KEY, Env:GBRAIN_DATABASE_URL -ErrorAction SilentlyContinue
    $env:PATH = $pathBefore
    if (-not $Win) { if ($null -eq $pathMixed) { Remove-Item Env:Path -ErrorAction SilentlyContinue } else { $env:Path = $pathMixed } }

    # A new brain where the kit chose Documents, closed by an antivirus: in the profile's folder instead; a
    # folder the user chose stays theirs, and the stop says why.
    # Windows only: the block's paths are written with backslashes, as install.ps1 runs on Windows alone.
    if ($Win) {
        $start = $ps1.IndexOf('$GuardMoved = $false'); $end = $ps1.IndexOf('# 3. Hooks')
        $vaultStep = [scriptblock]::Create($ps1.Substring($start, $end - $start))
        function Test-FolderGuard { return $false }
        $REPO = Join-Path $T "kit"
        New-Item -ItemType Directory -Path (Join-Path $REPO (Join-Path "vault-skeleton" "Profile")) -Force | Out-Null
        Set-Content -LiteralPath (Join-Path $REPO (Join-Path "vault-skeleton" "CLAUDE.md")) -Value "Run ~/.local/bin/gbq query" -Encoding ascii
        # A new brain's notes go through the kit's _kit.py, with the Python install.ps1 finds.
        $Py = Find-Python
        New-Item -ItemType Directory -Path "$REPO\engine\hooks" -Force | Out-Null
        Copy-Item -LiteralPath "$Kit\engine\hooks\_kit.py" -Destination "$REPO\engine\hooks"
        function Close([string]$Dir) {
            New-Item -ItemType Directory -Path $Dir -Force | Out-Null
            $null = & icacls.exe $Dir /deny "$($env:USERNAME):(OI)(CI)(W,AD,WD)"
        }
        function Open([string]$Dir) {
            $null = & icacls.exe $Dir /remove:d $env:USERNAME
        }
        New-Home; Remove-Item Env:BRAIN_DIR -ErrorAction SilentlyContinue
        $docs = Join-Path $H "Documents"; Close $docs
        $BrainDir = ""; $script:VaultDir = ""
        $out = Try-Said { . $vaultStep; $script:VaultDir = $BrainDir }; $thrown = $Thrown
        Open $docs
        Check (-not $thrown -and $VaultDir -ceq "$H\Brain" -and (Test-Path -LiteralPath (Join-Path $H (Join-Path "Brain" "CLAUDE.md"))) -and
               -not (Test-Path -LiteralPath (Join-Path $docs "Brain")) -and $out -match "Documents est protege") `
              "Documents closed by an antivirus: the new brain goes to the profile's folder: $VaultDir ; $thrown ; $($out.Trim() -replace '\r?\n', ' / ')"
        $note = "$(Get-Content -LiteralPath "$H\Brain\CLAUDE.md" -ErrorAction SilentlyContinue)"
        Check ($note -ceq "Run gbq query") "a new brain's notes name gbq without its folder, as PowerShell runs it: $note"
        New-Home; Close (Join-Path $H "closed"); $env:BRAIN_DIR = Join-Path (Join-Path $H "closed") "Brain"
        $BrainDir = ""
        $out = Try-Said { . $vaultStep }; $thrown = $Thrown
        Open (Join-Path $H "closed"); Remove-Item Env:BRAIN_DIR
        Check ($thrown -match "installation arretee" -and $out -match "(?m)^BIAB_ARRET=acces_documents_refuse\r?$" -and -not (Test-Path -LiteralPath (Join-Path $H "Brain"))) `
              "a folder the user chose, closed: BIAB_ARRET=acces_documents_refuse, nothing put elsewhere: $thrown"
        # A brain already in the profile's folder (its own profile folder named in French too), or where BRAIN_DIR
        # says it is with a "~": never a second and empty one beside it.
        foreach ($at in "Brain\Profile", "Brain\Profil", "my notes\Profile") {
            New-Home; $own = Split-Path -Parent (Join-Path $H $at)
            New-Item -ItemType Directory -Path (Join-Path $H $at) -Force | Out-Null
            if ($at -like "my notes*") { $env:BRAIN_DIR = "~\my notes" }
            $BrainDir = ""; $script:VaultDir = ""
            $out = Try-Said { . $vaultStep; $script:VaultDir = $BrainDir }; $thrown = $Thrown
            Remove-Item Env:BRAIN_DIR -ErrorAction SilentlyContinue
            Check (-not $thrown -and $VaultDir -ceq $own -and @(Get-ChildItem -LiteralPath $own).Count -eq 1 -and -not (Test-Path -LiteralPath (Join-Path $H "Documents"))) `
                  "a brain in ${at}: kept there, no second one: $VaultDir ; $thrown ; $($out.Trim() -replace '\r?\n', ' / ')"
        }
    } else { Write-Output "skip  a Documents an antivirus closes (Windows only)" }

    # _agents.py that does not answer: its sources are damaged (the app downloads them again), not the user's choice.
    $agentsLine = @($ps1 -split "\r?\n" | Where-Object { $_ -match "_agents\.py n'a pas repondu" })
    Check ($agentsLine.Count -eq 1 -and $agentsLine[0].Contains('-Arret "sources_abimees"')) "_agents.py silent: sources_abimees: $agentsLine"

    # A proxy that asks for the Windows login (407): Windows PowerShell's web requests offer it, before any download.
    $cred = '[Net.WebRequest]::DefaultWebProxy.Credentials = [Net.CredentialCache]::DefaultNetworkCredentials'
    $at = $ps1.IndexOf($cred)
    Check ($at -gt 0 -and $at -lt $ps1.IndexOf("Invoke-WebRequest -Uri")) "the proxy is offered the Windows login before any download"
    if ($at -gt 0 -and $Win) {
        $credLine = ($ps1.Substring($ps1.LastIndexOf("`n", $at) + 1) -split "\r?\n")[0]
        . ([scriptblock]::Create($credLine))
        Check ([Net.WebRequest]::DefaultWebProxy.Credentials -eq [Net.CredentialCache]::DefaultNetworkCredentials) "the Windows login set for the proxy: $credLine"
    }

    # The machine stays awake while install.ps1 runs, and lets go at the end and on any stop (a trap, not only
    # Fail's: a Copy-Item that throws too). Launched by the app, which keeps the PC awake itself, it compiles
    # nothing for it (Add-Type, which an antivirus may watch).
    $first = $ps1.IndexOf("`nSet-Awake `$true"); $home1 = $ps1.IndexOf("`n`$H = `$env:USERPROFILE")
    Check ((Has "Set-Awake") -and $first -gt 0 -and $first -lt $home1 -and $ps1.TrimEnd().EndsWith("Set-Awake `$false")) "no sleep during the install: Set-Awake on first, off at the end"
    $env:BIAB_APP = "1"
    $null = Said { Set-Awake $true }
    Remove-Item Env:BIAB_APP
    Check (-not ("BiabVeille.Etat" -as [type])) "launched by the app (BIAB_APP=1): Set-Awake compiles nothing"
    if ($Win) {
        $null = Said { Set-Awake $true }
        $on = [BiabVeille.Etat]::SetThreadExecutionState([int]::MinValue -bor 1)
        $null = Said { Set-Awake $false }
        $off = [BiabVeille.Etat]::SetThreadExecutionState([int]::MinValue)
        Check ($on -eq [uint32]2147483649 -and $off -eq [uint32]2147483648) "Set-Awake holds the PC awake, then lets go (the state before each call): $on, $off"
    } else { Write-Output "skip  Set-Awake's state (Windows only)" }
    $traps = @($ast.EndBlock.Traps | Where-Object { $_ })
    $trapAt = if ($traps.Count) { $traps[0].Extent.StartOffset } else { -1 }
    Check ($traps.Count -eq 1 -and $trapAt -gt $first -and $trapAt -lt $home1) "a trap right after Set-Awake `$true ($($traps.Count))"
    if ($traps.Count) {
        $script:Awake = @()
        function Set-Awake([bool]$On) { $script:Awake += $On }
        $caught = ""
        try { & ([scriptblock]::Create($traps[0].Extent.Text + "`nthrow 'arret'")) } catch { $caught = "$_" }
        Check ($caught -ceq "arret" -and $Awake.Count -eq 1 -and $Awake[0] -eq $false) "any stop lets the PC sleep again, and stops all the same: $caught ; $Awake"
    }
    # The reflection at 12:00 and 23:00 opens no black window (pythonw), as the nightly at 04:00.
    Check ($ps1.Contains('Register-BrainTask "BrainReflection" $Pyw ') -and $ps1.Contains('Register-BrainTask "BrainNightly" $Pyw ')) "BrainReflection runs pythonw.exe"
} finally {
    foreach ($n in $saved.Keys) { if ($null -eq $saved[$n]) { Remove-Item "Env:$n" -ErrorAction SilentlyContinue } else { Set-Item "Env:$n" $saved[$n] } }
    Remove-Item -LiteralPath $T -Recurse -Force -ErrorAction SilentlyContinue
}
Write-Output ""
Write-Output "$Failures failure(s)"
if ($Failures) { exit 1 }
