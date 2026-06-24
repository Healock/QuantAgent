from tortoise import fields, models

class PluginData(models.Model):
    id = fields.IntField(pk=True)
    bot = fields.ForeignKeyField('models.BotInstance', related_name='plugin_configs', null=True, description="为空则代表全局插件配置")
    
    plugin_name = fields.CharField(max_length=100, description="插件的唯一标识名")
    enabled = fields.BooleanField(default=False, description="是否启用")
    
    # 由 Pydantic ConfigBase 校验后存入的 JSON 数据
    config_data = fields.JSONField(default=dict, description="插件的具体配置参数")

    class Meta:
        table = "plugin_data"
        unique_together = (("bot", "plugin_name"),) # 一个机器人的同一个插件只能有一条配置