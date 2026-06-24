import asyncio
import logging
import traceback
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Type

from pydantic import BaseModel

from quantagent.core.logger import log_manager


class ConfigBase(BaseModel):
    class Config:
        extra = "allow"


class SandboxMethodType(str, Enum):
    TOOL = "TOOL"
    RPC = "RPC"
    EVENT = "EVENT"


class PluginLogger:
    def __init__(self, plugin_name: str, module_name: str):
        self.module_name = module_name
        self.prefix = f"[{plugin_name}]"
        self._logger = logging.getLogger(module_name)

    def _broadcast(self, level: str, msg: str, traceback_str: str = ""):
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                loop.create_task(log_manager.broadcast(level, self.module_name, msg, traceback_str))
        except Exception:
            pass

    def debug(self, msg: str, *args, **kwargs):
        self._logger.debug(f"{self.prefix} {msg}", *args, **kwargs)
        self._broadcast("DEBUG", msg)

    def info(self, msg: str, *args, **kwargs):
        self._logger.info(f"{self.prefix} {msg}", *args, **kwargs)
        self._broadcast("INFO", msg)

    def warning(self, msg: str, *args, **kwargs):
        self._logger.warning(f"{self.prefix} {msg}", *args, **kwargs)
        self._broadcast("WARNING", msg)

    def error(self, msg: str, *args, **kwargs):
        self._logger.error(f"{self.prefix} {msg}", *args, **kwargs)
        self._broadcast("ERROR", msg)

    def success(self, msg: str, *args, **kwargs):
        self._logger.info(f"{self.prefix} OK {msg}", *args, **kwargs)
        self._broadcast("SUCCESS", msg)

    def exception(self, msg: str, *args, **kwargs):
        self._logger.exception(f"{self.prefix} ERROR {msg}", *args, **kwargs)
        tb_str = traceback.format_exc()
        if tb_str == "NoneType: None\n":
            tb_str = ""
        self._broadcast("EXCEPTION", msg, tb_str)


class QuantAgentPlugin:
    def __init__(
        self,
        name: str,
        module_name: str,
        description: str = "",
        version: str = "1.0.0",
        author: str = "Unknown",
        url: str = "",
        is_builtin: bool = False,
    ):
        self.name = name
        self.module_name = module_name
        self.description = description
        self.version = version
        self.author = author
        self.url = url
        self.is_builtin = is_builtin

        self._config_model: Optional[Type[ConfigBase]] = None
        self._on_start_handlers: List[Callable] = []
        self._on_message_handlers: List[Callable] = []
        self._cleanup_handler: Optional[Callable] = None
        self._sandbox_methods: Dict[str, Dict[str, Any]] = {}
        self.logger = PluginLogger(name, module_name)

    def mount_config(self) -> Callable:
        def decorator(func: Callable[[], Type[ConfigBase]]):
            self._config_model = func()
            return func

        return decorator

    def on_start(self) -> Callable:
        def decorator(func: Callable):
            self._on_start_handlers.append(func)
            return func

        return decorator

    def on_bus_message(self, topic: str) -> Callable:
        def decorator(func: Callable):
            setattr(func, "__bus_topic__", topic)
            self._on_message_handlers.append(func)
            return func

        return decorator

    def mount_cleanup_method(self) -> Callable:
        def decorator(func: Callable):
            self._cleanup_handler = func
            return func

        return decorator

    def sandbox_method(self, type: SandboxMethodType = SandboxMethodType.TOOL) -> Callable:
        def decorator(func: Callable):
            self._sandbox_methods[func.__name__] = {
                "name": func.__name__,
                "type": type,
                "handler": func,
                "doc": func.__doc__ or "",
            }
            return func

        return decorator

    def get_config(self) -> ConfigBase:
        if self._config_model:
            return self._config_model()
        return ConfigBase()

    @property
    def config_schema(self) -> Optional[Dict[str, Any]]:
        if self._config_model:
            return self._config_model.model_json_schema()
        return None
