# Call Agent Project Instructions

These instructions apply only to this repository.

## Project scope

PhoneBot is a Windows desktop AI phone agent. Keep project changes inside this
repository and follow the existing Python, FastAPI, SQLite, and static-dashboard
patterns. Read the relevant setup or implementation documentation before changing
deployment, licensing, or call-handling behavior.

## What belongs in Git

- Track application source, tests, SQL migrations, build/configuration source,
  documentation, and safe templates such as `.env.example`.
- Track the bundled runtime and model assets in `vendor/` and `models/` with Git
  LFS. Keep `.gitattributes` in sync with `setup_git_lfs.ps1` and
  `setup_git_lfs.sh`.
- Track `PhoneBot.spec` and `.dockerignore`; they are project inputs, not build
  outputs.
- Do not track generated installer/build outputs under `installer/Output/`,
  `dist/`, or `build/`.

## Never commit

- `.env` files other than `.env.example`, credentials, API tokens, private keys,
  or signing certificates.
- Local databases, user data, logs, caches, virtual environments, and temporary
  files.
- The generated installer executable. GitHub limits individual Git LFS files;
  distribute installers through an appropriate release/download channel.

Before staging, inspect `git status --short` and use `git check-ignore -v
<path>` for sensitive or generated files. Never force-add ignored secrets or
local data.

## Validation

Run focused tests for the changed behavior. For Python changes, use the relevant
tests under `tests/`; do not run or package calls against real phone numbers or
live Twilio credentials unless explicitly requested.
