FROM node:22-slim

RUN useradd -m -s /bin/bash claw_sandbox

WORKDIR /sandbox

RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-pip && \
    ln -sf /usr/bin/python3 /usr/local/bin/python && \
    apt-get clean && rm -rf /var/lib/apt/lists/*

COPY sandbox/requirements.txt .
RUN pip3 install --break-system-packages --no-cache-dir -r requirements.txt && \
    npm install -g openclaw@latest

COPY sandbox/runner.py .
COPY quantagent_strategy ./quantagent_strategy

RUN chown -R claw_sandbox:claw_sandbox /sandbox
USER claw_sandbox

ENV PYTHONUNBUFFERED=1

CMD ["python", "runner.py"]
