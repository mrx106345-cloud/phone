# Git LFS Setup Script for PhoneBot (PowerShell)
# This script helps set up Git LFS for large binary files

Write-Host "=== PhoneBot Git LFS Setup ===" -ForegroundColor Green
Write-Host ""

# Check if git lfs is installed
$gitLfsInstalled = Get-Command git-lfs -ErrorAction SilentlyContinue
if (-not $gitLfsInstalled) {
    Write-Host "Git LFS is not installed." -ForegroundColor Red
    Write-Host "Please install Git LFS from: https://git-lfs.github.com/" -ForegroundColor Yellow
    Write-Host "Or run: git lfs install (if you have Git for Windows)" -ForegroundColor Yellow
    exit 1
}

Write-Host "Git LFS is installed." -ForegroundColor Green
Write-Host ""

# Initialize Git LFS
Write-Host "Initializing Git LFS..." -ForegroundColor Cyan
git lfs install
Write-Host ""

# Track large file patterns
Write-Host "Tracking large file patterns..." -ForegroundColor Cyan
git lfs track "vendor/**/*.exe"
git lfs track "vendor/**/*.dll"
git lfs track "vendor/**/*.so"
git lfs track "vendor/**/*.dylib"
git lfs track "models/**/*.onnx"
git lfs track "models/**/*.gguf"
git lfs track "vendor/ollama-models/**"
git lfs track "vendor/piper/**"
git lfs track "vendor/whisper/**"
git lfs track "dist/**"
git lfs track "installer/Output/*.exe"
Write-Host ""

# Update .gitignore to exclude build artifacts
Write-Host "Updating .gitignore..." -ForegroundColor Cyan
$gitignoreContent = @"

# Build artifacts (Git LFS handles dist/)
dist/
build/
installer/Output/

# Large model files (Git LFS handles vendor/ and models/)
vendor/
models/

# Local data
*.db
*.sqlite
*.sqlite3
phone_agent.db
phone_agent.db-wal
phone_agent.db-shm

# Secrets
.env
.env.*
!.env.example
keygen/license_priv.pem
*.key
*.pem
!keygen/license_pub.pem
!vendor/license_pub.pem
"@

Add-Content -Path .gitignore -Value $gitignoreContent
Write-Host ""

# Commit .gitattributes
Write-Host "Committing .gitattributes..." -ForegroundColor Cyan
git add .gitattributes .gitignore
git commit -m "Add Git LFS tracking for large binary files"
Write-Host ""

Write-Host "=== Setup Complete ===" -ForegroundColor Green
Write-Host ""
Write-Host "Next steps:" -ForegroundColor Yellow
Write-Host "1. Remove large files from git history (if already committed):"
Write-Host "   git lfs migrate import --include='vendor/**,models/**,dist/**'"
Write-Host ""
Write-Host "2. Push to GitHub:"
Write-Host "   git push origin main"
Write-Host ""
Write-Host "3. If you still have issues, consider:" -ForegroundColor Yellow
Write-Host "   - Using GitHub Releases for binaries"
Write-Host "   - Creating a separate binary repository"
Write-Host "   - Adding a download script to fetch binaries during install"
