FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /sandbox
RUN pip install --no-cache-dir numpy==2.4.6 pandas==3.0.3 pandas-ta-classic==0.6.20
COPY quantagent_strategy/ ./quantagent_strategy/

USER 65534:0
CMD ["python", "-m", "quantagent_strategy.runner", "/job/input.json", "/job/output.json"]
