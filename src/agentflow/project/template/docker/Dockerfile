# Holds AgentFlow and the packages in requirements.txt. Your project isn't copied
# in: compose.yaml shares its folder with the container when it runs.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp

# So that the page can say which files aren't committed yet
RUN apt-get update && apt-get install --yes --no-install-recommends git && rm -rf /var/lib/apt/lists/*

COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir "gittielabs-agentflow[serve,mcp]>=AGENTFLOW_VERSION" -r /tmp/requirements.txt

WORKDIR /project
USER 1000:1000
CMD ["agentflow", "serve", "--host", "0.0.0.0"]
