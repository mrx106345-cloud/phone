# PhoneBot - GitHub Repository Setup Instructions

## Current Status

This repository contains the PhoneBot project code, but the initial git push failed due to large binary files (vendor binaries, models, build artifacts totaling ~4GB).

## What's in This Repository

✅ **Included:**
- Complete source code (Python, HTML, SQL)
- Configuration files (.env.example, Dockerfile, docker-compose.yml)
- Documentation (README.md, SETUP_GUIDE.md, IMPLEMENTATION_NOTES.md)
- Test suite
- Migration scripts
- PyInstaller spec file
- Inno Setup installer script

❌ **NOT Included (Too Large for Git):**
- `vendor/` - Ollama runtime, Piper TTS, faster-whisper models (~3GB)
- `models/` - Piper voice models (~500MB)
- `dist/` - PyInstaller build output
- `installer/Output/` - Final installer executable

## Quick Start for Developers

### Option 1: Use Git LFS (Recommended)

```powershell
# Install Git LFS
# Windows: https://git-lfs.github.com/
# Or included with Git for Windows

# Run the setup script
.\setup_git_lfs.ps1

# This will:
# - Initialize Git LFS
# - Track large file patterns
# - Update .gitignore
# - Commit .gitattributes
```

### Option 2: Manual Git LFS Setup

```bash
# Initialize Git LFS
git lfs install

# Track large files
git lfs track "vendor/**"
git lfs track "models/**"
git lfs track "dist/**"
git lfs track "installer/Output/*.exe"

# Commit
git add .gitattributes
git commit -m "Add Git LFS tracking"
```

### Option 3: Exclude Binaries from Git

If you don't want to use Git LFS, you can:

1. **Exclude vendor/ and models/ from git:**
   ```bash
   # Add to .gitignore
   vendor/
   models/
   dist/
   installer/Output/
   ```

2. **Create a download script** to fetch binaries during setup:
   ```bash
   # scripts/download_vendor.sh
   # Downloads Ollama, Piper, Whisper models from official sources
   ```

3. **Document the download process** in README.md

## Complete Documentation

For detailed information about the project, see:
- **COMPLETE_PROJECT_DOCUMENTATION.md** - Comprehensive technical documentation (1079 lines)
- **README.md** - User-facing documentation
- **SETUP_GUIDE.md** - Installation guide for customers
- **IMPLEMENTATION_NOTES.md** - Technical implementation details

## For Another Agent to Continue

If you're an AI agent continuing this project, the documentation file `COMPLETE_PROJECT_DOCUMENTATION.md` contains:

1. **What was skipped in Git** - List of large files and why push failed
2. **Complete setup process** - Step-by-step from clone to build
3. **Project structure** - Full directory tree
4. **All components** - 10 major services explained
5. **API endpoints** - All 75+ routes documented
6. **Database schema** - All tables and fields
7. **Known issues** - Honest gaps and verification gaps
8. **Next steps** - Specific tasks to complete

## Immediate Next Steps

1. **Fix Git Push:**
   - Run `setup_git_lfs.ps1` to set up Git LFS
   - Or exclude vendor/ from git and add download script
   - Push again with `git push origin main`

2. **Complete Verification:**
   - Test live Twilio inbound call
   - Test with live Redis server
   - Verify PyInstaller build on clean machine
   - Install Inno Setup and rebuild installer

3. **Address Known Issues:**
   - Wire Redis queue backend to BullMQ
   - Enforce RBAC on all canonical routes
   - Call `emit_webhook()` from engine status transitions
   - Implement actual Twilio recording capture

## License System

This project uses Ed25519 machine-bound licensing:
- Private key: `keygen/license_priv.pem` (NEVER commit, NEVER ship)
- Public key: `vendor/license_pub.pem` (SHIPPED with product)
- Key generation: `keygen/keygen.py` (PRIVILEGED - pryonx only)

**IMPORTANT:** Never commit `keygen/license_priv.pem` to any repository.

## Contact

For license keys and support, contact the vendor/reseller.

For technical issues, refer to the documentation files listed above.
