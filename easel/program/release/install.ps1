# Installs easel on Windows. easel is one program, and it needs nothing else but Google Chrome.
#
#   powershell -NoProfile -Command "irm https://github.com/adamalshoomary/easel/releases/latest/download/install.ps1 | iex"
#
# The script downloads the program for this computer and checks its hash. The program puts itself in ~\.easel\bin, writes
# the easel skill for coding agents, and asks once whether to put its folder on the command path. No admin rights are needed.
# EASEL_PATH=yes or EASEL_PATH=no answers that question, for an agent that installs easel for a student.
# EASEL_FROM sets another address for the release files; the tests use it.
# Keep this file ASCII: irm reads it as text without a character set.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'   # the progress bar of Windows PowerShell 5.1 makes a download many times slower
$From = 'https://github.com/adamalshoomary/easel/releases/latest/download'
if ($env:EASEL_FROM) { $From = $env:EASEL_FROM.TrimEnd('/') }

$Cpu = $env:PROCESSOR_ARCHITEW6432
if (-not $Cpu) { $Cpu = $env:PROCESSOR_ARCHITECTURE }
$Name = 'easel-windows-amd64.exe'
if ($Cpu -eq 'ARM64') { $Name = 'easel-windows-arm64.exe' }
elseif ($Cpu -ne 'AMD64') { throw "easel: there is no easel program for a $Cpu processor. Nothing was installed." }

$Tmp = Join-Path ([System.IO.Path]::GetTempPath()) ("easel-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $Tmp | Out-Null
try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    Write-Host 'Downloading easel.'
    $Exe = Join-Path $Tmp 'easel.exe'
    $Sums = Join-Path $Tmp 'SHA256SUMS'
    try {
        Invoke-WebRequest -UseBasicParsing -Uri "$From/SHA256SUMS" -OutFile $Sums
        Invoke-WebRequest -UseBasicParsing -Uri "$From/$Name" -OutFile $Exe
    }
    catch { throw "easel: the download from $From failed. Nothing was installed. Check the internet connection, then run this command again." }
    $Want = ''
    foreach ($Line in Get-Content $Sums) { $F = $Line -split '\s+'; if ($F.Count -ge 2 -and $F[1] -eq $Name) { $Want = $F[0] } }
    if (-not $Want -or (Get-FileHash -Algorithm SHA256 $Exe).Hash -ne $Want) { throw 'easel: the download arrived damaged. Nothing was installed. Run this command again.' }
    # The program asks its question in this window. An agent's shell has no window to type in: the program then prints PATH_QUESTION.
    $Install = @('install')
    if ($env:EASEL_PATH) { $Install += @('--path', $env:EASEL_PATH) }
    try { & $Exe @Install }
    catch {
        # Smart App Control allows a program only when it has a signature or a good reputation. No setting allows one program.
        throw "easel: Windows did not let the easel program run. Nothing was installed. Windows says: $($_.Exception.Message)"
    }
    if ($LASTEXITCODE -ne 0) { throw 'easel: the last install step failed. Run this command again.' }
}
finally {
    Remove-Item -Recurse -Force $Tmp -ErrorAction SilentlyContinue
}
