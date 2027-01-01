#!/bin/bash
# Checks a project in Docker, using a package built from this copy of the source
# and a pretend model. Usage: scripts/check_docker.sh dist/NAME.whl
set -euo pipefail

wheel=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
port=${AGENTFLOW_PORT:-8466}
folder=$(mktemp -d)
cd "$folder"
fail() { echo "FAILED: $1" >&2; docker compose logs >&2 || true; exit 1; }
trap 'docker compose down --rmi local --timeout 1 >/dev/null 2>&1 || true; kill ${service:-} 2>/dev/null || true' EXIT

python=${PYTHON:-python3}
"$python" -m venv "$folder/.venv"
"$folder/.venv/bin/pip" install --quiet "$wheel"
"$folder/.venv/bin/agentflow" init project --provider anthropic
mv project/* project/.[a-z]* . && rmdir project

# Install this package in place of the released one
cp "$wheel" .
echo '!*.whl' >> .dockerignore
"$python" - <<'PY'
from pathlib import Path
text = Path("Dockerfile").read_text()
added = 'COPY *.whl /tmp/\nRUN pip install --no-cache-dir "$(ls /tmp/*.whl)[serve,anthropic]"\n'
Path("Dockerfile").write_text(text.replace("COPY requirements.txt", added + "COPY requirements.txt", 1))
PY

cat > tools/pretend.py <<'PY'
from agentflow.project import project
from agentflow.types import AgentResponse

class Pretend:
    async def chat(self, messages, **options):
        return AgentResponse(text="An article from Docker", stop_reason="end_turn")

project.create_provider = lambda *args: Pretend()
PY
secret=a-key-that-must-stay-private
printf 'STOCK_KEY=stock-key-12345678\nANTHROPIC_API_KEY=%s\nAGENTFLOW_UID=%s\nAGENTFLOW_GID=%s\nAGENTFLOW_PORT=%s\n' \
  "$secret" "$(id -u)" "$(id -g)" "$port" > .env

# The page says where each file stands in this repository
in_git() { git -c user.name=Check -c user.email=check@example.com -c commit.gpgsign=false -c core.hooksPath=/dev/null "$@"; }
in_git init --quiet . && in_git add agentflow.yaml context tools && in_git commit --quiet --message "Start"

docker compose up --build --detach --quiet-pull
for _ in $(seq 30); do
  link=$(docker compose logs --no-log-prefix | grep -o "http://127.0.0.1:$port/#token=[A-Za-z0-9_-]*" || true)
  [ -n "$link" ] && break
  sleep 0.5
done
[ -n "$link" ] || fail "no link was shown"

home="http://127.0.0.1:$port"
ask() { curl -fsS -b cookies -c cookies -H "Origin: $home" -H "Content-Type: application/json" "$@"; }
curl -fsS --retry 10 --retry-connrefused "$home/" | grep -q "<title>AgentFlow</title>" || fail "no page"
ask "$home/api/session" -d "{\"token\": \"${link#*token=}\"}" || fail "the link didn't sign in"
ask "$home/api/project" | grep -q '"article"' || fail "the example workflow isn't listed"

run=$(ask "$home/api/runs" -d '{"kind": "workflow", "target": "article", "message": "tea", "variables": {}}' \
  | "$python" -c 'import json, sys; print(json.load(sys.stdin)["id"])')
ask --max-time 20 "$home/api/runs/$run/stream" | grep -q "An article from Docker" || fail "the run gave no answer"
[ -O ".agentflow/runs/$run/run.json" ] || fail "the run's files aren't here, or belong to someone else"

# Agents, shared text and workflows can be changed from the page, and nothing else can be
look() { "$python" -c "import json, sys; d = json.load(sys.stdin); print($1)"; }
[ "$(ask "$home/api/project" | look 'd["editing"]')" = None ] || fail "editing should be on"
save() { # Renames an agent or shared text
  ask "$home/api/edit/open" -d "{\"kind\": \"$1\", \"start\": {\"source\": \"file\", \"name\": \"$2\"}}" | look \
    'json.dumps({"kind": "'"$1"'", "start": {"source": "file", "name": "'"$2"'"}, "hash": d["hash"], "changes": {"name": "'"$3"'"}})' \
    | ask "$home/api/edit/save" -d @- >/dev/null
}
agent=$(ask "$home/api/project" | look 'd["agents"][0]["name"]')
stands() { ask "$home/api/project" | look "next(((t['git'] or {}).get('state') for t in d['$1'] if t['name'] == '$2'), 'missing')"; }
[ "$(stands agents "$agent")" = committed ] || fail "the agent should be committed, but is: $(stands agents "$agent")"
save agent "$agent" renamed || fail "the agent couldn't be saved"
file=$(grep -rl "^name: renamed" context/agents)
[ -n "$file" ] && [ -O "$file" ] || fail "the saved agent isn't here, or belongs to someone else"
grep -rq "agent: renamed" context/workflows || fail "the workflow doesn't use the agent's new name"
[ "$(stands workflows article)" = changed ] || fail "the workflow should be changed, but is: $(stands workflows article)"
ask "$home/api/edit/save" -d '{"kind": "text", "start": {"source": "new"}, "hash": null,
  "changes": {"name": "first", "body": "Hi"}}' >/dev/null || fail "new shared text couldn't be saved"
save text shared/first.context.md second || fail "the shared text couldn't be renamed"
[ -O context/shared/second.context.md ] && [ ! -e context/shared/first.context.md ] || fail "the shared text wasn't moved"

ask "$home/api/edit/save" -d '{"kind": "workflow", "start": {"source": "new"}, "hash": null, "changes": {"name": "made",
  "steps": {"added": [{"after": null, "id": "only", "agent": "renamed"}]}}}' >/dev/null || fail "a new workflow couldn't be saved"
[ -O context/workflows/made.workflow.md ] || fail "the new workflow isn't here, or belongs to someone else"
ask "$home/api/project" | grep -q '"made"' || fail "the new workflow isn't listed"

# A tool made on the page can call a service on this computer, and its key isn't in what comes back
"$python" -c '
import http.server, json, sys
class Stock(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args): pass
    def do_GET(self):
        body = json.dumps({"path": self.path, "key": self.headers["X-Api-Key"], "count": 42}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
server = http.server.HTTPServer(("127.0.0.1" if sys.platform == "darwin" else "0.0.0.0", 0), Stock)
print(server.server_port, flush=True); server.serve_forever()' > stock-port &
service=$!
for _ in $(seq 30); do [ -s stock-port ] && break; sleep 0.1; done
tool='{"kind": "tool", "start": {"source": "new"}, "hash": null, "changes": {"name": "stock", "body": "Counts stock.",
  "address": "http://host.docker.internal:'$(cat stock-port)'/items/{item}", "inputs": [{"name": "item", "kind": "text", "was": null}],
  "keys": [{"variable": "STOCK_KEY", "place": "header", "name": "X-Api-Key", "before": ""}]}}'
tried=$(ask "$home/api/tools/try" -d "{\"edit\": $tool, \"inputs\": {\"item\": \"lamp\"}}") || fail "the tool couldn't be tried"
[ "$(look 'd["answer"]' <<< "$tried")" = "{'path': '/items/lamp', 'key': '[hidden]', 'count': 42}" ] || fail "the service answered: $tried"
ask "$home/api/edit/save" -d "$tool" >/dev/null || fail "the tool couldn't be saved"
[ -O context/tools/stock.tool.md ] || fail "the new tool isn't here, or belongs to someone else"
ask "$home/api/tools/try" -d '{"name": "stock", "inputs": {"item": "lamp"}}' | grep -q '"count": *42' || fail "the saved tool didn't work"

# Each check says what it found, so that a command that didn't run can't look like success
inside() { docker compose exec -T agentflow sh -c "$1"; }
wrote=$(inside 'touch /project/.agentflow/x && echo history; touch /project/context/x && echo context
  for name in x tools/x .env agentflow.yaml .git/x; do touch /project/$name 2>/dev/null && echo $name; done; true')
[ "$wrote" = "history
context" ] || fail "the container should only write to the history and context, but wrote: $wrote"
image=$(docker compose images --quiet)
found=$(docker run --rm "$image" sh -c "echo looked; ls -A /project
  grep -rlsF --exclude-dir=proc --exclude-dir=sys --exclude-dir=template -e $secret -e 'packages your tools need' -i / ; true")
[ "$found" = "looked
/tmp/requirements.txt" ] || fail "the image should hold nothing of the project but requirements.txt: $found"

# As in projects made before 0.17
"$python" - <<'PY'
from pathlib import Path
path = Path("compose.yaml")
path.write_text("".join(line for line in path.open() if "/project/context" not in line))
PY
docker compose up --detach
for _ in $(seq 30); do
  editing=$(ask "$home/api/project" 2>/dev/null | look 'd["editing"]' 2>/dev/null || true)
  [ -n "$editing" ] && break
  sleep 0.5
done
[ "$editing" = "no permission in Docker" ] || fail "without its folder, editing should be off, but is: $editing"

SECONDS=0
docker compose down
[ "$SECONDS" -lt 5 ] || fail "stopping took $SECONDS seconds"
echo "Docker works"
