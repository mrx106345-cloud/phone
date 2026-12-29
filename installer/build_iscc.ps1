$dir = 'C:\Users\debde\OneDrive\Desktop\call_agent\installer\Output'
$log = Join-Path $dir 'iscc_build.log'
$exitf = Join-Path $dir 'iscc_exit.txt'
Remove-Item $exitf -Force -ErrorAction SilentlyContinue
Set-Content -Path (Join-Path $dir 'iscc_started.txt') -Value (Get-Date -Format 'o')
try {
    & 'C:\Users\debde\AppData\Local\Programs\Inno Setup 6\ISCC.exe' 'C:\Users\debde\OneDrive\Desktop\call_agent\installer\setup.iss' *> $log
    $code = $LASTEXITCODE
} catch {
    $code = -1
    Add-Content -Path $log -Value "FATAL: $_"
}
Set-Content -Path $exitf -Value "$code"
