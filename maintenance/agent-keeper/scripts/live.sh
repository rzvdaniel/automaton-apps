# Prints one running agent's progress: "json=<one line>", then "---", then the last 200 lines of its output. Changes nothing.
# agent-run.sh writes $AK_HOME/agent-runs/<run id>.log and .json; AK_RUN is the run id (digits only, checked by the app).
f="$AK_HOME/agent-runs/$AK_RUN"
if [ -f "$f.json" ]; then echo "json=$(tr -d '\r\n' < "$f.json" | head -c 4000)"; else echo "json="; fi
echo "---"
if [ -f "$f.log" ]; then tail -n 200 "$f.log" | cut -c1-400; fi
