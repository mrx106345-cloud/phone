# Git and Large Asset Setup

This guide applies to the `call_agent` repository only.

## What belongs in Git

| Content | Git policy |
|---|---|
| Python source, tests, migrations, docs, setup/build scripts | Regular Git |
| `.env.example`, `PhoneBot.spec`, `.dockerignore` | Regular Git |
| Runtime/model binaries under `vendor/` and voice models under `models/` | Git LFS |
| `.env` and other environment files, except `.env.example` | Ignore; may contain credentials |
| Local databases, logs, caches, virtual environments | Ignore |
| `installer/Output/`, `dist/`, `build/` | Ignore generated output |
| Private signing keys, certificates, API keys, and tokens | Never commit |

The generated installer is intentionally excluded. The current installer is
larger than GitHub's 2 GB per-file Git LFS limit; publish it through a suitable
release or download service instead.

## Verified push status

As of 2026-12-31, `main` is pushed and synchronized with
`https://github.com/mrx106345-cloud/phone.git`.

- Audit commit: `0dccabe349df9036c8f3a8a13d70c96f742287bc`
- Local and remote synchronization must be checked with
  `git rev-parse HEAD` and `git rev-parse origin/main`
- Total tracked files: 189
- Git LFS-tracked files: 82
- All project Markdown documents are tracked and pushed
- `phone_agent.db`, `.env*` files, private keys, caches, build output, and
  `installer/Output/` remain excluded

## Initial repository migration

The original commits contain large files as regular Git blobs. Adding LFS rules
alone does not fix those old commits. Before the first push, migrate the asset
history and remove the generated installer history. These operations rewrite
local commit IDs; the configured GitHub remote must remain empty unless you
intend to coordinate a history replacement.

1. Install Git LFS and `git-filter-repo`, then verify the correct repository:

   ```powershell
   git rev-parse --show-toplevel
   git remote -v
   git status --short
   git lfs install
   ```

2. Commit the project tracking policy and documentation changes after reviewing
   the staged file list:

   ```powershell
   git add .gitattributes .gitignore .dockerignore PhoneBot.spec AGENTS.md README.md GITHUB_SETUP_INSTRUCTIONS.md COMPLETE_PROJECT_DOCUMENTATION.md setup_git_lfs.ps1 setup_git_lfs.sh
   git status --short
   git commit -m "Document Git LFS and project tracking policy"
   ```

3. Migrate committed runtime and model files:

   ```powershell
   git lfs migrate import --include-ref=refs/heads/main --skip-fetch --include="vendor/**/*.exe,vendor/**/*.dll,vendor/**/*.bin,vendor/**/*.onnx,vendor/ollama-models/blobs/**,models/piper/*.onnx"
   ```

4. Remove generated installer artifacts from all local commits:

   ```powershell
   git filter-repo --path installer/Output/ --invert-paths
   ```

   `git-filter-repo` may remove the `origin` remote as a safety measure. Confirm
   the target URL again before restoring it.

5. Verify the rewritten history before pushing:

   ```powershell
   git lfs ls-files
   git lfs migrate info --everything --above=50MB
   git status --short --ignored
   git remote -v
   ```

   Confirm that the installer is not in `git ls-files`, and that `.env`,
   `phone_agent.db`, and private key files are ignored. Git LFS storage and
   bandwidth quotas apply; check the GitHub account's available quota before
   uploading several gigabytes of assets.

6. Push only after verification:

   ```powershell
   git push -u origin main
   ```

   This guide does not authorize force-pushing over an existing remote history.

## Cloning the project

Install Git LFS before cloning:

```powershell
git lfs install
git clone https://github.com/mrx106345-cloud/phone.git
cd phone
git lfs pull
```

See `README.md` for the application overview and `COMPLETE_PROJECT_DOCUMENTATION.md`
for architecture, configuration, build, and troubleshooting details.
