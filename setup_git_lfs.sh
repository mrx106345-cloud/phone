#!/bin/bash
# Git LFS Setup Script for PhoneBot
# This script helps set up Git LFS for large binary files

echo "=== PhoneBot Git LFS Setup ==="
echo ""

# Check if git lfs is installed
if ! command -v git lfs &> /dev/null; then
    echo "Git LFS is not installed. Installing..."
    # For Windows with Git for Windows, git lfs is usually included
    # For manual install: https://git-lfs.github.com/
    echo "Please install Git LFS from: https://git-lfs.github.com/"
    exit 1
fi

echo "Git LFS is installed."
echo ""

# Initialize Git LFS
echo "Initializing Git LFS..."
git lfs install
echo ""

# Track large file patterns
echo "Tracking large file patterns..."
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
echo ""

# Update .gitignore to exclude build artifacts
echo "Updating .gitignore..."
cat >> .gitignore << 'EOF'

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
EOF
echo ""

# Commit .gitattributes
echo "Committing .gitattributes..."
git add .gitattributes .gitignore
git commit -m "Add Git LFS tracking for large binary files"
echo ""

echo "=== Setup Complete ==="
echo ""
echo "Next steps:"
echo "1. Remove large files from git history (if already committed):"
echo "   git lfs migrate import --include='vendor/**,models/**,dist/**'"
echo ""
echo "2. Push to GitHub:"
echo "   git push origin main"
echo ""
echo "3. If you still have issues, consider:"
echo "   - Using GitHub Releases for binaries"
echo "   - Creating a separate binary repository"
echo "   - Adding a download script to fetch binaries during install"
