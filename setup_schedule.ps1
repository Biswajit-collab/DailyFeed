$taskName = "DailyFeed-Weekly-Sunday-9AM"
$python = Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"
$script = "D:\AI\DailyFeed\dailyfeed.py"

if (-not (Test-Path -LiteralPath $python)) {
    throw "Python 3.12 was not found at $python. Update this script to your Python executable."
}

$action = New-ScheduledTaskAction `
    -Execute $python `
    -Argument "`"$script`"" `
    -WorkingDirectory "D:\AI\DailyFeed"
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Sunday -At "9:00AM"
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal `
    -UserId "$env:USERDOMAIN\$env:USERNAME" `
    -LogonType Interactive `
    -RunLevel Limited

Register-ScheduledTask `
    -TaskName $taskName `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -Principal $principal `
    -Force

Write-Host "Registered $taskName for Sundays at 9:00 AM."
