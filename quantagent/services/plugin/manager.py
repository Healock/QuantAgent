import sys
import importlib
import traceback
from pathlib import Path
from typing import Dict, List, Optional, Any
from pydantic import BaseModel

# 假设我们在上一步的基类中导出 QuantAgentPlugin
from quantagent.api.plugin import QuantAgentPlugin

class FailedPluginInfo(BaseModel):
    """用于 WebUI 呈现的加载失败信息"""
    module_name: str
    file_path: str
    error_message: str
    stack_trace: str
    is_builtin: bool

class PluginManager:
    def __init__(self):
        self.loaded_plugins: Dict[str, QuantAgentPlugin] = {}
        self.failed_plugins: Dict[str, FailedPluginInfo] = {}
        self.loaded_module_names: set = set()
        
        # 定义扫描目录
        self.base_dir = Path.cwd() / "plugins"
        self.builtin_dir = self.base_dir / "builtin"
        self.third_party_dir = self.base_dir / "third_party"
        
        # 确保目录存在
        self.builtin_dir.mkdir(parents=True, exist_ok=True)
        self.third_party_dir.mkdir(parents=True, exist_ok=True)

    async def init_plugins(self):
        """系统启动时的全量扫描与加载"""
        # 将 plugins 目录临时加入系统路径，确保 importlib 能够找到
        if str(self.base_dir) not in sys.path:
            sys.path.insert(0, str(self.base_dir))
        
        await self._scan_directory(self.builtin_dir, is_builtin=True)
        await self._scan_directory(self.third_party_dir, is_builtin=False)

    async def _scan_directory(self, directory: Path, is_builtin: bool):
        for item in directory.iterdir():
            if item.is_file() and item.suffix == ".py" and item.name != "__init__.py":
                module_path = f"{directory.name}.{item.stem}"
                await self._load_plugin(module_path, item, is_builtin)
            elif item.is_dir() and (item / "__init__.py").exists():
                module_path = f"{directory.name}.{item.name}"
                await self._load_plugin(module_path, item, is_builtin)

    async def _load_plugin(self, module_path: str, path: Path, is_builtin: bool):
        module_name = module_path.split(".")[-1]
        try:
            module = importlib.import_module(module_path)
        except Exception as e:
            self.failed_plugins[module_path] = FailedPluginInfo(
                module_name=module_name,
                file_path=str(path),
                error_message=str(e),
                stack_trace=traceback.format_exc(),
                is_builtin=is_builtin
            )
            return

        if not hasattr(module, "plugin"):
            self.failed_plugins[module_path] = FailedPluginInfo(
                module_name=module_name,
                file_path=str(path),
                error_message="模块中未找到 `plugin` 实例",
                stack_trace="",
                is_builtin=is_builtin
            )
            return

        plugin: QuantAgentPlugin = module.plugin
        
        # 初始化与生命周期触发
        try:
            # 执行插件注册的 on_start 钩子
            for handler in plugin._on_start_handlers:
                # 实际运行中，你可以把后台任务丢给 asyncio.create_task()
                await handler()
        except Exception as e:
            plugin.logger.exception("插件 on_start 初始化失败")
            self.failed_plugins[module_path] = FailedPluginInfo(
                module_name=module_name,
                file_path=str(path),
                error_message=f"初始化失败: {e}",
                stack_trace=traceback.format_exc(),
                is_builtin=is_builtin
            )
            return

        plugin.logger.success("插件加载成功")
        self.loaded_plugins[plugin.module_name] = plugin
        self.loaded_module_names.add(module_path)
        
        # 如果之前在 failed 里，现在成功了就移除
        self.failed_plugins.pop(module_path, None)

    async def unload_plugin(self, module_name: str):
        """优雅卸载（与前端 WebUI 的停用按钮联动）"""
        plugin = self.loaded_plugins.get(module_name)
        if not plugin:
            return
        
        # 1. 执行清理钩子
        if plugin._cleanup_handler:
            try:
                await plugin._cleanup_handler()
            except Exception as e:
                plugin.logger.exception(f"清理钩子执行异常: {e}")

        # 2. 状态移除
        self.loaded_plugins.pop(module_name, None)
        
        # 注意：这里我们保留 sys.modules，直到用户点击“重载”才去踢掉缓存
        plugin.logger.info("插件已被安全卸载")

    async def reload_plugin(self, module_name: str, is_builtin: bool = False):
        """热重载核心魔法（与代码编辑器联动）"""
        # 1. 先安全卸载
        await self.unload_plugin(module_name)
        
        # 2. 踢出 Python 模块缓存 (硬核部分)
        # 找到完整的包路径 (如 builtin.news)
        target_mod = next((m for m in self.loaded_module_names if m.endswith(f".{module_name}")), None)
        if target_mod and target_mod in sys.modules:
            sys.modules.pop(target_mod, None)
            self.loaded_module_names.discard(target_mod)

        # 3. 重新导入
        # 根据是否内置，决定基础路径
        dir_name = "builtin" if is_builtin else "third_party"
        module_path = f"{dir_name}.{module_name}"
        path = self.base_dir / dir_name / f"{module_name}.py" 
        
        await self._load_plugin(module_path, path, is_builtin)

    async def dispatch_bus_event(self, topic: str, data: Any):
        """与 Redis 总线的完美联动接口"""
        # 当 Redis 监听到消息时，直接调用此方法
        for plugin in self.loaded_plugins.values():
            for handler in plugin._on_message_handlers:
                if getattr(handler, "__bus_topic__", None) == topic:
                    try:
                        await handler(data)
                    except Exception as e:
                        plugin.logger.error(f"处理 {topic} 事件失败: {e}")

# 全局单例导出
plugin_manager = PluginManager()
