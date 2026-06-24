import asyncio
import logging
import traceback
from typing import Dict, Any
from uuid import UUID

from quantagent.models.bot_instance import BotInstance, BotStatus
from quantagent.core.logger import log_manager  # 复用我们做好的 WebSocket 日志

EXPERIMENTAL_DEMO_MANAGER = True


class DemoOpenClawAgent:
    """Experimental demo-only agent; not part of the production Bot sandbox path."""

    def __init__(self, name: str, system_prompt: str, mode: str):
        self.name = name
        self.system_prompt = system_prompt
        self.mode = mode
        self.skills = {}

    def register_skill(self, name: str, func: callable, description: str):
        """向 AI 大脑注入工具"""
        self.skills[name] = {"func": func, "description": description}

    async def think_and_act(self, context: dict):
        return {"status": "demo_noop", "context": context}


MockOpenClawAgent = DemoOpenClawAgent

# ==========================================
# 机器人运行容器 (Nekro 风格)
# ==========================================
class BotWrapper:
    """
    封装 OpenClaw 实例、数据库记录和异步后台任务。
    就像 Nekro 里每个 Agent 都有自己的独立沙盒一样。
    """
    def __init__(self, db_bot: BotInstance):
        self.bot_id = str(db_bot.id)
        self.name = db_bot.name
        self.mode = db_bot.mode
        
        # 1. 初始化大脑
        self.agent = DemoOpenClawAgent(
            name=db_bot.name,
            system_prompt=db_bot.system_prompt,
            mode=db_bot.mode
        )
        
        # 2. 状态与任务句柄
        self.is_running = False
        self._main_task: asyncio.Task | None = None

    async def _mount_skills(self):
        """
        核心魔法：从已启用的插件中，把技能注入给这个 OpenClaw。
        这里预留了接口，未来和 PluginManager 联动。
        """
        # 示例：挂载基础技能
        self.agent.register_skill(
            name="get_current_price",
            func=lambda symbol: 65000.0,
            description="Demo-only fixed price helper; not a live market source."
        )

    async def start(self):
        self.is_running = True
        await self._mount_skills()
        self._main_task = asyncio.create_task(self._run_loop())

    async def stop(self):
        self.is_running = False
        if self._main_task and not self._main_task.done():
            self._main_task.cancel()
            try:
                await self._main_task
            except asyncio.CancelledError:
                pass

    async def _run_loop(self):
        """机器人的生命周期主循环：定时巡检或等待事件唤醒"""
        while self.is_running:
            try:
                # 模拟每隔一段时间进行一次行情巡检
                await asyncio.sleep(10)  # 测试时设短一点
                # await self.agent.think_and_act({"event": "cron_check"})
            except asyncio.CancelledError:
                break
            except Exception as e:
                # 把机器人的崩溃日志推送到前端 WebUI
                tb_str = traceback.format_exc()
                asyncio.create_task(
                    log_manager.broadcast("ERROR", f"Bot-{self.name}", f"运行时异常: {e}", tb_str)
                )
                await asyncio.sleep(5)  # 崩溃后防抖重试

# ==========================================
# 全局机器人管理器
# ==========================================
class BotManager:
    def __init__(self):
        self.active_bots: Dict[str, BotWrapper] = {}
        self.logger = logging.getLogger("BotManager")

    def _broadcast_log(self, level: str, msg: str):
        """联动前端系统日志页面"""
        asyncio.create_task(log_manager.broadcast(level, "BotManager", msg))

    async def start_bot(self, bot_id: UUID | str) -> bool:
        """启动机器人：读库 -> 实例化 -> 挂载技能 -> 跑后台任务"""
        bot_id_str = str(bot_id)
        if bot_id_str in self.active_bots:
            self._broadcast_log("WARNING", f"机器人 {bot_id_str} 已经在运行中。")
            return False

        db_bot = await BotInstance.get_or_none(id=bot_id)
        if not db_bot:
            self._broadcast_log("ERROR", f"启动失败：找不到机器人 {bot_id_str} 的配置。")
            return False

        try:
            # 实例化沙盒包装器
            wrapper = BotWrapper(db_bot)
            await wrapper.start()
            
            self.active_bots[bot_id_str] = wrapper
            
            # 更新数据库状态
            db_bot.status = BotStatus.RUNNING
            await db_bot.save()
            
            self._broadcast_log("SUCCESS", f"机器人 [{db_bot.name}] 启动成功，OpenClaw 大脑已上线。")
            return True
        except Exception as e:
            self._broadcast_log("ERROR", f"机器人 [{db_bot.name}] 启动异常: {e}")
            return False

    async def stop_bot(self, bot_id: UUID | str) -> bool:
        """停止机器人：取消任务 -> 释放内存 -> 更新状态"""
        bot_id_str = str(bot_id)
        wrapper = self.active_bots.get(bot_id_str)
        
        if not wrapper:
            return False

        await wrapper.stop()
        self.active_bots.pop(bot_id_str, None)
        
        db_bot = await BotInstance.get_or_none(id=bot_id)
        if db_bot:
            db_bot.status = BotStatus.STOPPED
            await db_bot.save()

        self._broadcast_log("INFO", f"机器人 [{wrapper.name}] 已安全停机，资源已释放。")
        return True

# 全局单例
bot_manager = BotManager()
