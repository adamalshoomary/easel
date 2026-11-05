# Installs easel on Windows: the easel command, and the easel skill for coding agents that read Agent Skills.
#
#   powershell -NoProfile -Command "irm https://github.com/adamalshoomary/easel/releases/latest/download/install.ps1 | iex"
#
# easel needs Python 3.8 or newer. Without it, this script changes nothing and says how to get it (owner, 2026-10-19).
# The skill needs its whole folder: SKILL.md, claude-in-chrome.md, VERSION and scripts\.
# Claude Code reads ~\.claude\skills. Codex, Gemini CLI, Cursor and most other agents read ~\.agents\skills.
# Then the helper writes the easel command in ~\.easel\bin and asks once whether to put it on the command path.
# EASEL_PATH=yes or EASEL_PATH=no answers that question, for an agent that installs easel for a student.
# A release holds its files flat. EASEL_FROM sets another address for them; CI uses it to test a build.
# Keep this file ASCII: irm reads it as text without a character set.
$ErrorActionPreference = 'Stop'
$From = 'https://github.com/adamalshoomary/easel/releases/latest/download'
if ($env:EASEL_FROM) { $From = $env:EASEL_FROM.TrimEnd('/') }
$Files = [ordered]@{ 'VERSION' = 'VERSION'; 'SKILL.md' = 'SKILL.md'; 'claude-in-chrome.md' = 'claude-in-chrome.md'; 'easel.py' = 'scripts\easel.py'; 'scrape.js' = 'scripts\scrape.js'; 'viewer.js' = 'scripts\viewer.js' }

# The first Python 3.8 or newer. The python.exe that only opens the Microsoft Store fails the check.
$Py = $null
foreach ($C in @(@{ Exe = 'py'; Args = @('-3') }, @{ Exe = 'python'; Args = @() }, @{ Exe = 'python3'; Args = @() })) {
    if (-not (Get-Command $C.Exe -ErrorAction SilentlyContinue)) { continue }
    $Check = @($C.Args) + @('-c', 'import sys; sys.exit(sys.version_info < (3, 8))')
    $Was = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try { & $C.Exe @Check *> $null } catch { }
    $Ok = ($LASTEXITCODE -eq 0)
    $ErrorActionPreference = $Was
    if ($Ok) { $Py = $C; break }
}
if (-not $Py) {
    throw "easel needs Python 3.8 or newer, and this computer has none. Nothing was installed. Install Python with: winget install -e --id Python.Python.3.12 --scope user. Then open a new PowerShell window and run this command again."
}

$Tmp = Join-Path ([System.IO.Path]::GetTempPath()) ("easel-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path (Join-Path $Tmp 'scripts') | Out-Null
try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    foreach ($Name in $Files.Keys) {
        try { Invoke-WebRequest -UseBasicParsing -Uri "$From/$Name" -OutFile (Join-Path $Tmp $Files[$Name]) }
        catch { throw "easel: could not download $Name from $From. Try again, or install with: npx skills add adamalshoomary/easel -g" }
    }
    foreach ($Dest in @((Join-Path $HOME '.claude\skills\easel'), (Join-Path $HOME '.agents\skills\easel'))) {
        New-Item -ItemType Directory -Force -Path (Join-Path $Dest 'scripts') | Out-Null
        foreach ($Rel in $Files.Values) { Copy-Item (Join-Path $Tmp $Rel) -Destination (Join-Path $Dest $Rel) -Force }
        Write-Host "installed: $Dest"
    }
}
finally {
    Remove-Item -Recurse -Force $Tmp -ErrorAction SilentlyContinue
}

# The helper asks its question in this window. An agent's shell has no window to type in: the helper then prints PATH_QUESTION.
$Install = @($Py.Args) + @((Join-Path $HOME '.claude\skills\easel\scripts\easel.py'), 'install')
if ($env:EASEL_PATH) { $Install += @('--path', $env:EASEL_PATH) }
& $Py.Exe @Install
if ($LASTEXITCODE -ne 0) { throw "easel: the last install step failed. Run this command again." }
