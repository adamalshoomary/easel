# Installs easel on Windows: the easel command, and the easel skill for coding agents that read Agent Skills.
#
#   powershell -NoProfile -Command "irm https://github.com/adamalshoomary/easel/releases/latest/download/install.ps1 | iex"
#
# easel needs Python 3.8 or newer. Without it, this script installs nothing until Python is there.
# The skill needs its whole folder: SKILL.md, claude-in-chrome.md, VERSION and scripts\.
# Claude Code reads ~\.claude\skills. Codex, Gemini CLI, Cursor and most other agents read ~\.agents\skills.
# Then the helper writes the easel command in ~\.easel\bin and asks once whether to put it on the command path.
# EASEL_PATH=yes or EASEL_PATH=no answers that question, for an agent that installs easel for a student.
# Without Python, the script asks once and installs Python 3.12 for this user with winget. EASEL_PYTHON=yes or no answers.
# A release holds its files flat. EASEL_FROM sets another address for them; CI uses it to test a build.
# Keep this file ASCII: irm reads it as text without a character set.
$ErrorActionPreference = 'Stop'
$From = 'https://github.com/adamalshoomary/easel/releases/latest/download'
if ($env:EASEL_FROM) { $From = $env:EASEL_FROM.TrimEnd('/') }
$Files = [ordered]@{ 'VERSION' = 'VERSION'; 'SKILL.md' = 'SKILL.md'; 'claude-in-chrome.md' = 'claude-in-chrome.md'; 'easel.py' = 'scripts\easel.py'; 'scrape.js' = 'scripts\scrape.js'; 'viewer.js' = 'scripts\viewer.js' }

# The first Python 3.8 or newer. The python.exe that only opens the Microsoft Store fails the check.
# A Python that winget installed for this user is found in its folder too: this window has the old PATH.
function Find-Python {
    $Cands = @(@{ Exe = 'py'; Args = @('-3') }, @{ Exe = 'python'; Args = @() }, @{ Exe = 'python3'; Args = @() })
    $Own = Join-Path $env:LOCALAPPDATA 'Programs\Python'
    if (Test-Path $Own) {
        Get-ChildItem -Path $Own -Directory -Filter 'Python3*' | Sort-Object Name -Descending | ForEach-Object {
            $Exe = Join-Path $_.FullName 'python.exe'
            if (Test-Path $Exe) { $Cands += @{ Exe = $Exe; Args = @() } }
        }
    }
    foreach ($C in $Cands) {
        if (-not (Get-Command $C.Exe -ErrorAction SilentlyContinue)) { continue }
        $Check = @($C.Args) + @('-c', 'import sys; sys.exit(sys.version_info < (3, 8))')
        $Was = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        try { & $C.Exe @Check *> $null } catch { }
        $Ok = ($LASTEXITCODE -eq 0)
        $ErrorActionPreference = $Was
        if ($Ok) { return $C }
    }
    return $null
}

$Py = Find-Python
$Manual = "Install Python with: winget install -e --id Python.Python.3.12 --scope user. Then open a new PowerShell window and run this command again."
if (-not $Py) {
    # Owner, 2026-11-05: ask once, then install Python for this user. No admin rights. An agent sets EASEL_PYTHON=yes or no.
    $Answer = $env:EASEL_PYTHON
    if (-not $Answer) {
        if ([Console]::IsInputRedirected) { throw "easel needs Python 3.8 or newer, and this computer has none. Nothing was installed. $Manual" }
        $Answer = Read-Host "easel needs Python 3.8 or newer, and this computer has none. Install Python 3.12 for you now? About 30 MB, no admin rights needed. [Y/n]"
    }
    if ($Answer -match '^\s*n') { throw "easel needs Python 3.8 or newer. Nothing was installed. $Manual" }
    if (-not (Get-Command 'winget' -ErrorAction SilentlyContinue)) {
        throw "easel needs Python 3.8 or newer, and this computer has no winget to install it. Nothing was installed. Get Python from https://www.python.org/downloads/windows/, then open a new PowerShell window and run this command again."
    }
    Write-Host "Installing Python 3.12 with winget. This takes a minute or two."
    $Was = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    & winget install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements
    $ErrorActionPreference = $Was
    $Py = Find-Python
    if (-not $Py) { throw "Python did not install. Nothing else was installed. $Manual" }
    Write-Host "Python is installed."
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
