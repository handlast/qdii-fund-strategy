param(
  [string]$Title = "Codex 需要你确认",
  [string]$Prompt = "请选择一个选项：",
  [string[]]$Option = @(),
  [string]$Json = "",
  [ValidateSet("id","label","json")]
  [string]$Format = "id",
  [double]$Timeout = 0,
  [string]$AutoSelect = "",
  [switch]$HeadlessCheck
)

$ErrorActionPreference = "Stop"
$script = Join-Path $PSScriptRoot "popup.py"
$argsList = @($script, "--title", $Title, "--prompt", $Prompt, "--format", $Format)
foreach ($o in $Option) {
  $argsList += @("--option", $o)
}
if ($Json) { $argsList += @("--json", $Json) }
if ($Timeout -gt 0) { $argsList += @("--timeout", "$Timeout") }
if ($AutoSelect) { $argsList += @("--auto-select", $AutoSelect) }
if ($HeadlessCheck) { $argsList += "--headless-check" }

& python @argsList
exit $LASTEXITCODE
