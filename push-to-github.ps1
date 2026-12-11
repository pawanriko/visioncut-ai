param(
  [string]$RepoName = "ai-video-editor",
  [ValidateSet("public","private")][string]$Visibility = "private"
)

$ErrorActionPreference = "Stop"
function Need($name) { if (-not (Get-Command $name -ErrorAction SilentlyContinue)) { throw "$name is required but was not found in PATH." } }

Need git
if (-not (Test-Path ".git")) {
  git init
  git branch -M main
}

git add -A
git status

# Commit (no-op safe)
git diff --cached --quiet
if ($LASTEXITCODE -ne 0) {
  git commit -m "Initial commit: AI video editor (Phase 1/2 foundation)"
} else {
  Write-Host "Nothing to commit."
}

# Create/push GitHub repo (requires: gh auth login)
if (Get-Command gh -ErrorAction SilentlyContinue) {
  gh repo view "$RepoName" 2>$null
  if ($LASTEXITCODE -ne 0) {
    gh repo create "$RepoName" --$Visibility --source=. --remote=origin --push
  } else {
    if (-not (git remote get-url origin 2>$null)) { gh repo set-default "$RepoName" | Out-Null }
    if (-not (git remote get-url origin 2>$null)) { git remote add origin "https://github.com/$(gh api user -q .login)/$RepoName.git" }
    git push -u origin main
  }
} else {
  Write-Host ""
  Write-Host "gh CLI not found. Repo committed locally. To push manually:"
  Write-Host "  1) Create an empty repo named $RepoName on GitHub"
  Write-Host "  2) git remote add origin https://github.com/<YOUR_USER>/$RepoName.git"
  Write-Host "  3) git push -u origin main"
}