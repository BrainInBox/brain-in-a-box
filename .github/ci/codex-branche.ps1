# The user's own Codex (~\.codex) gets the brain from install.ps1: the kit's one hook, approved, and its
# block in AGENTS.md. All that was there before the kit (a copy in RUNNER_TEMP\user-codex) is kept.
# Used by test.yml (job windows), without the Codex CLI and then with it: & .github/ci/codex-branche.ps1 <what install.ps1 said>
param([Parameter(Mandatory = $true)][string]$Said)
$ErrorActionPreference = "Stop"
$H = $env:USERPROFILE
$C = "$H\.codex"
$own = "$env:RUNNER_TEMP\user-codex"
if ((Get-Content -LiteralPath $Said -Raw) -notmatch 'Codex : ton cerveau y est branche, son hook approuve pour toi ; /hooks dans Codex') { throw "install.ps1 does not say that Codex gets the brain" }
$py = (@((Get-Content "$H\.claude\settings.json" -Raw | ConvertFrom-Json).hooks.UserPromptSubmit.hooks)[0]).command
$j = Get-Content "$C\hooks.json" -Raw | ConvertFrom-Json
if ($j.hooks.Stop[0].hooks[0].command -ne "mine.cmd") { throw "the user's hook was lost" }
$kit = @($j.hooks.SessionStart.hooks)
$want = "& '$py' '$H\.claude\hooks\brain\agent-bridge.py' --agent codex"
if ($kit.Count -ne 1 -or $kit[0].command -cne $want -or $kit[0].timeout -ne 30) { throw "hooks.json has $($kit | ConvertTo-Json -Compress), not $want" }
$toml = [IO.File]::ReadAllText("$C\config.toml")
if (-not $toml.StartsWith([IO.File]::ReadAllText("$own\config.toml"), [StringComparison]::Ordinal)) { throw "the user's config.toml was not kept as it was" }
if ([regex]::Matches($toml, '(?m)^\[hooks\.state\."').Count -ne 1 -or [regex]::Matches($toml, '(?m)^trusted_hash = "sha256:[0-9a-f]{64}"').Count -ne 1) { throw "config.toml does not approve one hook" }
foreach ($n in "hooks.json", "config.toml") { if (@(Get-ChildItem "$C\$n.bak-*").Count -ne 1) { throw "$n was not backed up once" } }
$am = [IO.File]::ReadAllText("$C\AGENTS.md")
if (-not $am.StartsWith([IO.File]::ReadAllText("$own\AGENTS.md"), [StringComparison]::Ordinal)) { throw "the user's AGENTS.md was not kept as it was" }
if ([regex]::Matches($am, "<!-- brain-in-a-box -->").Count -ne 1) { throw "AGENTS.md does not have the kit's block once" }
# PowerShell, where Codex runs it, would find nothing by its folder.
if (-not $am.Contains('`gbq query "') -or $am.Contains("~/.local/bin/")) { throw "AGENTS.md does not name gbq by its name alone" }
# No gbq rule on Windows: gbq.cmd goes through cmd.exe, which reads an & in its arguments again.
if (Test-Path "$C\rules") { throw "a rules folder in Codex's home: gbq would run without asking" }
$V = "$H\Documents\Brain"
if ((git -C $V ls-files AGENTS.md) -ne "AGENTS.md") { throw "the vault's AGENTS.md is not there, or not committed" }
