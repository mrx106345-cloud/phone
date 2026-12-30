# Set up Git LFS filters for PhoneBot's bundled runtime and model assets.

$ErrorActionPreference = "Stop"

if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    throw "Git is not installed or is not on PATH."
}

git rev-parse --show-toplevel
if ($LASTEXITCODE -ne 0) {
    throw "Run this script from inside the call_agent Git repository."
}

git lfs version
if ($LASTEXITCODE -ne 0) {
    throw "Git LFS is required. Install it from https://git-lfs.github.com/."
}

git lfs install
if ($LASTEXITCODE -ne 0) {
    throw "Could not initialize Git LFS."
}

$patterns = @(
    "vendor/**/*.exe",
    "vendor/**/*.dll",
    "vendor/**/*.bin",
    "vendor/**/*.onnx",
    "vendor/ollama-models/blobs/**",
    "models/piper/*.onnx"
)

foreach ($pattern in $patterns) {
    git lfs track $pattern
    if ($LASTEXITCODE -ne 0) {
        throw "Could not configure Git LFS for $pattern."
    }
}

Write-Host "Git LFS rules are configured in .gitattributes."
Write-Host "Review GITHUB_SETUP_INSTRUCTIONS.md before migrating history or pushing."
