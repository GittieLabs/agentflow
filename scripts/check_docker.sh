#!/bin/bash
# Checks a project in Docker, using a package built from this copy of the source
# and a pretend model. Usage: scripts/check_docker.sh dist/NAME.whl
set -euo pipefail

wheel=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
port=${AGENTFLOW_PORT:-8466}
folder=$(mktemp -d)
cd "$folder"
fail() { echo "FAILED: $1" >&2; docker compose logs >&2 || true; exit 1; }
trap 'docker compose down --rmi local --timeout 1 >/dev/null 2>&1 || true' EXIT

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
printf 'ANTHROPIC_API_KEY=%s\nAGENTFLOW_UID=%s\nAGENTFLOW_GID=%s\nAGENTFLOW_PORT=%s\n' \
  "$secret" "$(id -u)" "$(id -g)" "$port" > .env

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

# Each check says what it found, so that a command that didn't run can't look like success
inside() { docker compose exec -T agentflow sh -c "$1"; }
wrote=$(inside 'touch /project/.agentflow/x && echo history; touch /project/x 2>/dev/null && echo project; true')
[ "$wrote" = history ] || fail "the container should only write to the history, but wrote: $wrote"
image=$(docker compose images --quiet)
found=$(docker run --rm "$image" sh -c "echo looked; ls -A /project
  grep -rlsF --exclude-dir=proc --exclude-dir=sys --exclude-dir=template -e $secret -e 'packages your tools need' -i / ; true")
[ "$found" = "looked
/tmp/requirements.txt" ] || fail "the image should hold nothing of the project but requirements.txt: $found"

SECONDS=0
docker compose down
[ "$SECONDS" -lt 5 ] || fail "stopping took $SECONDS seconds"
echo "Docker works"
