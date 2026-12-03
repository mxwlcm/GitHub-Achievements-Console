<#
.SYNOPSIS
    Daily Pull Shark Gold Automation (Auto-stopping at target PR count)
.DESCRIPTION
    Designed to run once per calendar day (e.g., via Windows Task Scheduler at logon).
    Creates and merges a daily batch of varied conventional-commit Pull Requests with
    safe pacing and automatic rate-limit handling. Persists progress in state.json
    and automatically disables its own Scheduled Task once TargetPRs is reached.

.EXAMPLE
    .\pull-shark-daily.ps1 -RepoOwner "YOUR_USER" -RepoName "YOUR_REPO" -DailyBatch 80 -TargetPRs 1024
.EXAMPLE
    .\pull-shark-daily.ps1 -RepoOwner "YOUR_USER" -RepoName "YOUR_REPO" -CoAuthorName "Friend" -CoAuthorEmail "12345+Friend@users.noreply.github.com"
#>

param(
    [Parameter(Mandatory = $true)]
    [string]$RepoOwner,

    [Parameter(Mandatory = $true)]
    [string]$RepoName,

    [string]$Token = $env:GITHUB_TOKEN,
    [int]$DailyBatch = 80,
    [int]$TargetPRs = 1025,
    [string]$BaseDir = "$PSScriptRoot\.pull-shark-state",
    [string]$TaskName = "PullSharkDailyGold",
    [string]$CoAuthorName = "",
    [string]$CoAuthorEmail = "",
    [int]$StartupDelaySeconds = 0
)

$ErrorActionPreference = "Continue"

if (-not (Test-Path $BaseDir)) {
    New-Item -ItemType Directory -Path $BaseDir -Force | Out-Null
}

$LogFile   = Join-Path $BaseDir "pull-shark.log"
$StateFile = Join-Path $BaseDir "state.json"

function Write-Log {
    param([string]$Message)
    $ts = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    $line = "[$ts] $Message"
    Write-Host $line
    $line | Out-File -FilePath $LogFile -Append -Encoding utf8
}

if ($StartupDelaySeconds -gt 0) {
    Start-Sleep -Seconds $StartupDelaySeconds
}

# Load or initialize state
if (Test-Path $StateFile) {
    $state = Get-Content $StateFile -Raw | ConvertFrom-Json
} else {
    $state = [PSCustomObject]@{
        LastRunDate    = ""
        TotalMergedPRs = 0
    }
}

$today = Get-Date -Format "yyyy-MM-dd"

# 1. Check if goal already reached
if ($state.TotalMergedPRs -ge $TargetPRs) {
    Write-Log "Target reached ($($state.TotalMergedPRs)/$TargetPRs). Disabling scheduled task '$TaskName' if present."
    try { Disable-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue | Out-Null } catch {}
    exit 0
}

# 2. Enforce max 1 run per calendar day
if ($state.LastRunDate -eq $today) {
    Write-Log "Already ran today ($today). Exiting."
    exit 0
}

Write-Log "=== Starting daily Pull Shark run ($($state.TotalMergedPRs)/$TargetPRs) ==="

# 3. Resolve GitHub token (param -> env var -> Git Credential Manager)
if (-not $Token) {
    $credOutput = "protocol=https`nhost=github.com" | git credential fill 2>$null
    $tokenLine = $credOutput | Where-Object { $_ -like "password=*" } | Select-Object -First 1
    if ($tokenLine) {
        $Token = $tokenLine -replace "^password=", ""
    }
}

if (-not $Token) {
    Write-Log "ERROR: No GitHub token provided via -Token, GITHUB_TOKEN, or Git Credential Manager."
    exit 1
}

$headers = @{
    "Authorization"        = "Bearer $Token"
    "Accept"               = "application/vnd.github+json"
    "X-GitHub-Api-Version" = "2022-11-28"
    "User-Agent"           = "PullShark-Daily-Auto"
}

# Lock today's date immediately so a crash/reboot won't double-run
$state.LastRunDate = $today
$state | ConvertTo-Json | Set-Content -Path $StateFile -Encoding utf8

$remaining = $TargetPRs - $state.TotalMergedPRs
$batchSize = [Math]::Min($DailyBatch, $remaining)
$batchSuccess = 0

Write-Log "Planned batch size for today: $batchSize PRs."

# Varied conventional-commit task templates
$taskTemplates = @(
    @{ Type = "feat";     Scope = "cli";          Title = "add interactive achievement progress tracker";             Folder = "cli/modules";     Ext = "py"   },
    @{ Type = "fix";      Scope = "api";          Title = "handle rate limit 429 backoff gracefully";                 Folder = "src/utils";       Ext = "ts"   },
    @{ Type = "docs";     Scope = "badges";       Title = "update troubleshooting guide for cache latency";           Folder = "docs/faq";        Ext = "md"   },
    @{ Type = "perf";     Scope = "cache";        Title = "optimize credential caching layer";                        Folder = "src/cache";       Ext = "ts"   },
    @{ Type = "test";     Scope = "graphql";      Title = "add coverage for discussion answer mutations";             Folder = "tests/graphql";   Ext = "py"   },
    @{ Type = "refactor"; Scope = "logger";       Title = "standardize structured json log formatter";                Folder = "src/logger";      Ext = "ts"   },
    @{ Type = "docs";     Scope = "security";     Title = "add token rotation and security best practices";           Folder = "docs/security";   Ext = "md"   },
    @{ Type = "chore";    Scope = "config";       Title = "update linter rules and strict mode settings";             Folder = "configs/lint";    Ext = "json" },
    @{ Type = "feat";     Scope = "schema";       Title = "define json schema for badge tier requirements";           Folder = "data/schemas";    Ext = "json" },
    @{ Type = "fix";      Scope = "validator";    Title = "validate pull request merge status prior to archive";      Folder = "src/validator";   Ext = "ts"   }
)

for ($i = 1; $i -le $batchSize; $i++) {
    $prIndex = $state.TotalMergedPRs + 1
    try {
        $tpl = $taskTemplates[($prIndex - 1) % $taskTemplates.Count]
        $type   = $tpl.Type
        $scope  = $tpl.Scope
        $desc   = $tpl.Title
        $folder = $tpl.Folder
        $ext    = $tpl.Ext

        $commitMsg = "$type($scope): $desc (#$prIndex)"
        if ($CoAuthorName -and $CoAuthorEmail) {
            $commitMsg += "`n`nCo-authored-by: $CoAuthorName <$CoAuthorEmail>"
        }

        $prTitle    = "$type($scope): $desc"
        $filePath   = "$folder/task_$prIndex.$ext"
        $branchName = "$type/$scope-update-$prIndex-$(Get-Random -Minimum 100 -Maximum 999)"

        $fileContent = @"
# Module: $scope
# Type: $type
# Index: #$prIndex
# Timestamp: $(Get-Date -Format 'o')
# Description: $desc
"@

        # 1. Get latest main SHA
        $mainRef = Invoke-RestMethod -Uri "https://api.github.com/repos/$RepoOwner/$RepoName/git/ref/heads/main" -Headers $headers
        $parentSha = $mainRef.object.sha

        # 2. Create blob
        $blob = Invoke-RestMethod -Uri "https://api.github.com/repos/$RepoOwner/$RepoName/git/blobs" -Method Post -Headers $headers -Body (@{
            content  = $fileContent
            encoding = "utf-8"
        } | ConvertTo-Json)

        # 3. Create tree
        $tree = Invoke-RestMethod -Uri "https://api.github.com/repos/$RepoOwner/$RepoName/git/trees" -Method Post -Headers $headers -Body (@{
            base_tree = $parentSha
            tree      = @(
                @{
                    path = $filePath
                    mode = "100644"
                    type = "blob"
                    sha  = $blob.sha
                }
            )
        } | ConvertTo-Json)

        # 4. Create commit
        $commit = Invoke-RestMethod -Uri "https://api.github.com/repos/$RepoOwner/$RepoName/git/commits" -Method Post -Headers $headers -Body (@{
            message = $commitMsg
            tree    = $tree.sha
            parents = @($parentSha)
        } | ConvertTo-Json)

        # 5. Create branch
        $null = Invoke-RestMethod -Uri "https://api.github.com/repos/$RepoOwner/$RepoName/git/refs" -Method Post -Headers $headers -Body (@{
            ref = "refs/heads/$branchName"
            sha = $commit.sha
        } | ConvertTo-Json)

        # 6. Create PR
        $prBody = @"
### Summary
- **Module:** `$scope`
- **Type:** `$type`
- **Description:** $desc

### Checklist
- [x] Syntax verified
- [x] Ready for merge
"@
        $pr = Invoke-RestMethod -Uri "https://api.github.com/repos/$RepoOwner/$RepoName/pulls" -Method Post -Headers $headers -Body (@{
            title = $prTitle
            body  = $prBody
            head  = $branchName
            base  = "main"
        } | ConvertTo-Json)

        Start-Sleep -Seconds 1

        # 7. Merge PR with retry
        $merged = $false
        for ($attempt = 1; $attempt -le 3; $attempt++) {
            try {
                $null = Invoke-RestMethod -Uri "https://api.github.com/repos/$RepoOwner/$RepoName/pulls/$($pr.number)/merge" -Method Put -Headers $headers -Body (@{
                    merge_method = "merge"
                } | ConvertTo-Json)
                $merged = $true
                break
            } catch {
                Start-Sleep -Seconds 3
            }
        }

        # 8. Delete temporary branch
        try {
            $null = Invoke-RestMethod -Uri "https://api.github.com/repos/$RepoOwner/$RepoName/git/refs/heads/$branchName" -Method Delete -Headers $headers
        } catch {}

        if ($merged) {
            $batchSuccess++
            $state.TotalMergedPRs = $prIndex
            $state | ConvertTo-Json | Set-Content -Path $StateFile -Encoding utf8
        }
    } catch {
        Write-Log "Error on PR #$prIndex : $_"
        if ($_.Exception.Message -match "403|429") {
            Write-Log "Rate limit detected. Pausing until tomorrow."
            break
        }
        Start-Sleep -Seconds 5
    }

    Start-Sleep -Seconds 2
}

Write-Log "Daily run finished. Merged today: $batchSuccess | Total tracked: $($state.TotalMergedPRs)/$TargetPRs."

if ($state.TotalMergedPRs -ge $TargetPRs) {
    Write-Log "TARGET REACHED! Disabling scheduled task '$TaskName' if present."
    try { Disable-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue | Out-Null } catch {}
}
