# One local invocation per approved shot, never a batch submitter. No key access.
[CmdletBinding()]
param(
 [Parameter(Mandatory=$true)][ValidateRange(1,9999)][int]$Id,
 [Parameter(Mandatory=$true)][string]$JobRoot,
 [Parameter(Mandatory=$true)][string]$Briefs,
 [string]$Reference,
 [switch]$WithoutReference,
 [switch]$Explicit4K,
 [switch]$Submit,
 [switch]$RetryAuthorized,
 [string]$Size
)
$ErrorActionPreference='Stop'
if ([bool]$Reference -eq [bool]$WithoutReference) { throw 'Specify a reference, or explicitly select -WithoutReference when no reference applies.' }
$number=('{0:D2}' -f $Id)
$brief=(Resolve-Path -LiteralPath (Join-Path $Briefs "$number.txt")).Path
$prompt=[IO.File]::ReadAllText($brief,[Text.Encoding]::UTF8)
if ([string]::IsNullOrWhiteSpace($prompt)) {throw 'Empty brief.'}
$model=3; if ($Explicit4K) {$model=5}
if (!$Size) {if ($Explicit4K) {$Size='3840x2160'} else {$Size='2048x1152'}}
if ($Size -notmatch '^(\d{2,5})x(\d{2,5})$') {throw 'Expected WIDTHxHEIGHT'}
if (!$Explicit4K -and [Math]::Max([int]$Matches[1],[int]$Matches[2]) -ge 3840) {throw 'For a user-requested 4K image explicitly set -Explicit4K.'}
$tool=Join-Path $HOME '.agents\skills\codeproxy-image\scripts\image.ps1'
$params=@{Action='generate';Model=$model;Size=$Size;Prompt=$prompt}
if ($Reference) {$params.Reference=(Resolve-Path -LiteralPath $Reference).Path}
$root=$ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($JobRoot)
$shot=Join-Path $root $number
if ((Test-Path -LiteralPath $shot) -and !$RetryAuthorized) {throw 'A job already exists. Check its files; no duplicate request.'}
if ($RetryAuthorized -and !(Test-Path -LiteralPath $shot)) {throw 'Retry requires an existing job folder.'}
if (!$Submit) {Write-Output "DRY RUN: shot=$number, model=$model, size=$Size, brief=$brief, reference=$($params.Reference)";return}
if (!(Test-Path -LiteralPath $tool -PathType Leaf)) {throw 'Missing codeproxy-image; do not change provider.'}
if ($RetryAuthorized) {
 $previous=Get-ChildItem -LiteralPath $shot -Recurse -File | Where-Object {$_.Extension -in '.png','.jpg','.jpeg','.webp'}
 if ($previous) {throw 'Found a returned image; inspect it, do not retry this job.'}
 $folder=Join-Path $shot ('approved-'+[guid]::NewGuid().ToString('N'))
} else {$folder=$shot}
[void][IO.Directory]::CreateDirectory($root)
[void](New-Item -Path $folder -ItemType Directory -ErrorAction Stop)
Push-Location -LiteralPath $folder
try {
 $ProgressPreference='SilentlyContinue'
 [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12
 Copy-Item -LiteralPath $brief -Destination 'request.txt'
 $meta=[ordered]@{id=$Id;model=$model;size=$Size;reference=$params.Reference;state='submitted'}
 $meta | ConvertTo-Json | Set-Content -LiteralPath 'job.json' -Encoding UTF8
 $reply=& $tool @params
 $files=@(Get-ChildItem -LiteralPath 'generated-images' -File | Where-Object {$_.Extension -in '.png','.jpg','.jpeg','.webp'})
 if ($files.Count -ne 1) {throw 'Expected one result. Check the job folder before proceeding.'}
 $meta.state='returned';$meta.file=$files[0].FullName
 $meta | ConvertTo-Json | Set-Content -LiteralPath 'job.json' -Encoding UTF8
 Write-Output $meta.file
} finally { Pop-Location }
