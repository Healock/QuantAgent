from tortoise import fields, models


class ExchangeAdapter(models.Model):
    id = fields.UUIDField(pk=True)
    name = fields.CharField(max_length=50, description="Adapter display name")
    exchange_code = fields.CharField(max_length=50, description="CCXT exchange id")
    api_key = fields.CharField(max_length=255, null=True, description="Legacy plaintext key; cleared after migration")
    api_secret = fields.CharField(max_length=255, null=True, description="Legacy plaintext secret; cleared after migration")
    passphrase = fields.CharField(max_length=255, null=True, description="Legacy plaintext passphrase; cleared after migration")
    api_key_encrypted = fields.TextField(null=True)
    api_secret_encrypted = fields.TextField(null=True)
    passphrase_encrypted = fields.TextField(null=True)
    is_testnet = fields.BooleanField(default=False)
    supports_perpetual = fields.BooleanField(default=False)
    supports_isolated_margin = fields.BooleanField(default=False)
    supports_protective_orders = fields.BooleanField(default=False)
    tested_at = fields.DatetimeField(null=True)
    testnet_verified_at = fields.DatetimeField(null=True)
    testnet_verification_evidence = fields.JSONField(default=dict)
    verified_by_testnet_adapter_id = fields.UUIDField(null=True)
    live_verified_at = fields.DatetimeField(null=True)
    eligible_for_live = fields.BooleanField(default=False)
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = "exchange_adapters"
