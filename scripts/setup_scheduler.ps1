# Registers the agent to run every day at 8:00 AM. Run once: powershell -File scripts\setup_scheduler.ps1
#
# Look at it:   schtasks /query /tn "AtliQ_Morning_Digest_Agent" /v
# Run it now:   schtasks /run /tn "AtliQ_Morning_Digest_Agent"
# Remove it:    schtasks /delete /tn "AtliQ_Morning_Digest_Agent" /f
# Read the log: Get-Content logs\agent_daily.log -Tail 50
$bat = Join-Path $PSScriptRoot 'run_agent.bat'
schtasks /create /tn "AtliQ_Morning_Digest_Agent" /tr "`"$bat`"" /sc daily /st 08:00 /f
