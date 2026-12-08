import json
import logging
import os
from typing import Any, Tuple

import docker

from quantagent.api.routers.config import BasicEnvSettings
from quantagent.services.display_time import get_display_timezone

logger = logging.getLogger(__name__)


def _parse_octal_mode(value: str | None, default: int = 0o750) -> int:
    try:
        return int(str(value or ""), 8)
    except ValueError:
        return default


def sandbox_runtime_settings() -> dict[str, Any]:
    return {
        "image": os.getenv("QUANTAGENT_SANDBOX_IMAGE", "quantagent-sandbox:latest"),
        "network": os.getenv("QUANTAGENT_SANDBOX_NETWORK", "quantagent_default"),
        "host_root": os.getenv("QUANTAGENT_HOST_ROOT", os.getcwd()),
        "state_dir_mode": _parse_octal_mode(os.getenv("QUANTAGENT_SANDBOX_STATE_DIR_MODE"), 0o750),
    }


class BotManager:
    def __init__(self):
        try:
            self.client = docker.from_env()
            logger.info("BotManager connected to Docker.")
        except Exception as exc:
            logger.error("BotManager cannot connect to Docker: %s", exc)
            self.client = None

    def start_bot(
        self,
        bot_id: str,
        bot_config: dict,
        openclaw_config: dict,
        redis_url: str,
        model_fallbacks: str = "{}",
    ) -> Tuple[bool, str]:
        if not self.client:
            return False, "Docker client is not initialized"

        container_name = f"qa-bot-{bot_id}"
        self._remove_existing(container_name)

        runtime_config = bot_config.get("runtime_config") or {}
        settings = BasicEnvSettings()
        use_openclaw = bool(runtime_config.get("openclaw_enabled"))
        openclaw_command = str(runtime_config.get("openclaw_command") or settings.OPENCLAW_COMMAND)
        openclaw_agent_id = str(runtime_config.get("openclaw_agent_id") or settings.OPENCLAW_AGENT_ID)
        env_vars = {
            "BOT_ID": str(bot_id),
            "REDIS_URL": redis_url,
            "OPENCLAW_CONFIG": json.dumps(openclaw_config),
            "BOT_CONFIG": json.dumps(bot_config),
            "USE_OPENCLAW": "true" if use_openclaw else "false",
            "OPENCLAW_COMMAND": openclaw_command,
            "OPENCLAW_AGENT_ID": openclaw_agent_id,
            "QUANTAGENT_DISPLAY_TIMEZONE": get_display_timezone(settings.QUANTAGENT_DISPLAY_TIMEZONE),
            "GEMINI_API_KEY": settings.GEMINI_API_KEY,
            "QUANTAGENT_MODEL_FALLBACKS": model_fallbacks,
            "OPENCLAW_STATE_DIR": f"/data/openclaw/bots/{bot_id}",
        }
        sandbox_settings = sandbox_runtime_settings()
        container_state_dir = os.path.join(os.getcwd(), "data", "openclaw", "bots", str(bot_id))
        os.makedirs(container_state_dir, exist_ok=True)
        os.chmod(container_state_dir, sandbox_settings["state_dir_mode"])

        host_root = sandbox_settings["host_root"]
        state_host_dir = os.path.join(host_root, "data", "openclaw", "bots", str(bot_id))

        try:
            container = self.client.containers.run(
                image=sandbox_settings["image"],
                name=container_name,
                environment=env_vars,
                volumes={state_host_dir: {"bind": f"/data/openclaw/bots/{bot_id}", "mode": "rw"}},
                detach=True,
                network=sandbox_settings["network"],
                mem_limit="512m",
                cpu_quota=50000,
                labels={"quantagent.role": "bot-sandbox", "quantagent.bot_id": str(bot_id)},
            )
            logger.info("Started sandbox %s (%s).", container_name, container.short_id)
            return True, f"Sandbox started: {container.short_id}"
        except docker.errors.ImageNotFound:
            return False, json.dumps({"error": "image_missing", "image": sandbox_settings["image"]})
        except docker.errors.NotFound as exc:
            return False, json.dumps({"error": "docker_resource_missing", "message": str(exc), "network": sandbox_settings["network"]})
        except Exception as exc:
            logger.exception("Failed to start sandbox %s.", container_name)
            return False, json.dumps({"error": "sandbox_start_failed", "message": str(exc)})

    def stop_bot(self, bot_id: str) -> Tuple[bool, str]:
        if not self.client:
            return False, "Docker client is not initialized"

        container_name = f"qa-bot-{bot_id}"
        try:
            container = self.client.containers.get(container_name)
            container.stop(timeout=2)
            container.remove()
            logger.info("Stopped sandbox %s.", container_name)
            return True, "Sandbox stopped"
        except docker.errors.NotFound:
            return True, "Sandbox was already stopped"
        except Exception as exc:
            logger.exception("Failed to stop sandbox %s.", container_name)
            return False, str(exc)

    def get_logs(self, bot_id: str, tail: int = 200) -> dict[str, Any]:
        if not self.client:
            return {
                "container_name": f"qa-bot-{bot_id}",
                "exists": False,
                "status": "docker_unavailable",
                "logs": [],
                "error": "Docker client is not initialized",
            }

        container_name = f"qa-bot-{bot_id}"
        try:
            container = self.client.containers.get(container_name)
            raw_logs = container.logs(stdout=True, stderr=True, timestamps=True, tail=tail)
            text = raw_logs.decode("utf-8", errors="replace") if isinstance(raw_logs, bytes) else str(raw_logs)
            return {
                "container_name": container_name,
                "exists": True,
                "status": container.status,
                "logs": [line for line in text.splitlines() if line.strip()],
                "error": None,
            }
        except docker.errors.NotFound:
            return {
                "container_name": container_name,
                "exists": False,
                "status": "missing",
                "logs": [],
                "error": "Sandbox container is not running",
            }
        except Exception as exc:
            logger.exception("Failed to read sandbox logs for %s.", container_name)
            return {
                "container_name": container_name,
                "exists": False,
                "status": "error",
                "logs": [],
                "error": str(exc),
            }

    def get_status(self, bot_id: str) -> dict[str, Any]:
        container_name = f"qa-bot-{bot_id}"
        if not self.client:
            return {
                "container_name": container_name,
                "exists": False,
                "status": "docker_unavailable",
                "error": "Docker client is not initialized",
            }
        try:
            container = self.client.containers.get(container_name)
            return {
                "container_name": container_name,
                "exists": True,
                "status": container.status,
                "short_id": container.short_id,
                "error": None,
            }
        except docker.errors.NotFound:
            return {
                "container_name": container_name,
                "exists": False,
                "status": "missing",
                "error": "Sandbox container is not running",
            }
        except Exception as exc:
            logger.exception("Failed to inspect sandbox status for %s.", container_name)
            return {
                "container_name": container_name,
                "exists": False,
                "status": "error",
                "error": str(exc),
            }

    def _remove_existing(self, container_name: str):
        try:
            existing = self.client.containers.get(container_name)
            existing.remove(force=True)
            logger.info("Removed stale sandbox %s.", container_name)
        except docker.errors.NotFound:
            return


bot_manager = BotManager()
