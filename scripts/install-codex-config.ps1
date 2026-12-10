$ErrorActionPreference = 'Stop'
$careerpRoot = Split-Path -Parent $PSScriptRoot
$careerpMappings = @{
    'config/codex/careerp-release-reviewer.toml' = '.codex/agents/careerp-release-reviewer.toml'
    'skills/careerp-verify/SKILL.md' = '.agents/skills/careerp-verify/SKILL.md'
}
foreach ($careerpSource in $careerpMappings.Keys) {
    $careerpTarget = Join-Path $careerpRoot $careerpMappings[$careerpSource]
    if (-not (Test-Path -LiteralPath $careerpTarget)) {
        New-Item -ItemType Directory -Path (Split-Path -Parent $careerpTarget) -Force | Out-Null
        Copy-Item -LiteralPath (Join-Path $careerpRoot $careerpSource) -Destination $careerpTarget
    }
}

