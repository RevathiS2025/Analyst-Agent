# Registers the agent to run every day at 8:00 AM. Run once: powershell -File scripts\setup_scheduler.ps1
#
# Look at it:   schtasks /query /tn "Analyst_Agent_Daily" /v
# Run it now:   schtasks /run /tn "Analyst_Agent_Daily"
# Remove it:    schtasks /delete /tn "Analyst_Agent_Daily" /f
# Read the log: Get-Content logs\agent_daily.log -Tail 50
$bat = Join-Path $PSScriptRoot 'run_agent.bat'
schtasks /create /tn "Analyst_Agent_Daily" /tr "`"$bat`"" /sc daily /st 08:00 /f
