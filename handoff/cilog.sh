A=https://api.github.com/repos/calebgilbert98-jpg/HOCKEY-MANAGER; R=$1
for i in $(seq 1 26); do s=$(curl -sS "$A/actions/runs/$R" | python3 -I -c "import json,sys;x=json.load(sys.stdin);print(x['status'],x['conclusion'])"); case "$s" in completed*) break;; esac; sleep 20; done; echo $s
J=$(curl -sS "$A/actions/runs/$R/jobs" | python3 -I -c "import json,sys;print(json.load(sys.stdin)['jobs'][0]['id'])"); curl -sSL "$A/actions/jobs/$J/logs" | sed 's/^[^ ]* //' | sed -n '/passed, .*failed/,/Process completed\|##\[group\]/p'
