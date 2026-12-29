$dir = 'C:\Users\debde\OneDrive\Desktop\call_agent\installer\Output'
$log = Join-Path $dir 'iscc_rebrand.log'
$exitf = Join-Path $dir 'iscc_rebrand_exit.txt'
Remove-Item $exitf -Force -ErrorAction SilentlyContinue
try {
    & 'C:\Users\debde\AppData\Local\Programs\Inno Setup 6\ISCC.exe' '/DPB_BRAND=AcmeCRM' '/DPB_VERSION=9.9.9' 'C:\Users\debde\OneDrive\Desktop\call_agent\installer\setup.iss' *> $log
    $code = $LASTEXITCODE
} catch {
    $code = -1
    Add-Content -Path $log -Value "FATAL: $_"
}
Set-Content -Path $exitf -Value "$code"
