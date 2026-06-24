from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import Dict, Any

from quantagent.services.plugin.manager import plugin_manager
from quantagent.models.plugin_data import PluginData

router = APIRouter()

# --- 请求与响应 Schema ---
class PluginConfigUpdate(BaseModel):
    config_data: Dict[str, Any]

@router.get("/")
async def get_all_plugins():
    """获取所有插件列表（正常 + 报错）"""
    plugins = []
    
    # 正常加载的插件
    for module_name, plugin in plugin_manager.loaded_plugins.items():
        # 去数据库查一下是否启用
        db_record = await PluginData.get_or_none(plugin_name=module_name, bot=None)
        is_enabled = db_record.enabled if db_record else False
        
        plugins.append({
            "id": module_name,
            "name": plugin.name,
            "description": plugin.description,
            "version": plugin.version,
            "author": plugin.author,
            "is_builtin": plugin.is_builtin,
            "enabled": is_enabled,
            "has_config": plugin.config_schema is not None,
            "load_failed": False
        })
    
    # 加载失败的插件
    for module_path, failed_info in plugin_manager.failed_plugins.items():
        plugins.append({
            "id": failed_info.module_name,
            "name": failed_info.module_name,
            "description": failed_info.error_message,
            "is_builtin": failed_info.is_builtin,
            "enabled": False,
            "has_config": False,
            "load_failed": True,
            "stack_trace": failed_info.stack_trace
        })
    
    return {"status": "success", "data": plugins}

@router.post("/{module_name}/toggle")
async def toggle_plugin(module_name: str, enable: bool):
    """启用或停用插件"""
    plugin = plugin_manager.loaded_plugins.get(module_name)
    if not plugin:
        raise HTTPException(status_code=404, detail="插件未加载或不存在")
    
    # 更新数据库状态 (这里演示全局配置，bot=None)
    record, _ = await PluginData.get_or_create(plugin_name=module_name, bot=None)
    record.enabled = enable
    await record.save()
    
    # 如果是停用，执行热卸载清理
    if not enable:
        await plugin_manager.unload_plugin(module_name)
    else:
        # 如果是启用，可以触发 reload_plugin 重新挂载
        await plugin_manager.reload_plugin(module_name, is_builtin=plugin.is_builtin)
    
    return {"status": "success", "message": f"插件已{'启用' if enable else '停用'}"}

@router.get("/{module_name}/config")
async def get_plugin_config_schema(module_name: str):
    """获取前端动态渲染表单所需的 Schema 及当前值"""
    plugin = plugin_manager.loaded_plugins.get(module_name)
    if not plugin or not plugin.config_schema:
        raise HTTPException(status_code=404, detail="插件无配置项")
    
    db_record = await PluginData.get_or_none(plugin_name=module_name, bot=None)
    current_values = db_record.config_data if db_record else {}
    
    return {
        "status": "success",
        "data": {
            "schema": plugin.config_schema, # Pydantic 自动生成的 JSON Schema
            "current_values": current_values # 数据库里存的当前配置
        }
    }

@router.post("/{module_name}/config")
async def save_plugin_config(module_name: str, payload: PluginConfigUpdate):
    """保存插件配置参数"""
    plugin = plugin_manager.loaded_plugins.get(module_name)
    if not plugin:
        raise HTTPException(status_code=404, detail="插件未加载")
    
    # 强类型校验：用插件自己挂载的 BaseModel 去校验前端传来的 JSON
    try:
        if plugin._config_model:
            validated_data = plugin._config_model(**payload.config_data)
    except Exception as e:
        raise HTTPException(status_code=422, detail=f"参数校验失败: {str(e)}")

    # 存入数据库
    record, _ = await PluginData.get_or_create(plugin_name=module_name, bot=None)
    record.config_data = validated_data.model_dump()
    await record.save()
    
    # 触发插件热重载让新配置生效
    await plugin_manager.reload_plugin(module_name, is_builtin=plugin.is_builtin)
    
    return {"status": "success", "message": "配置已保存并生效"}
