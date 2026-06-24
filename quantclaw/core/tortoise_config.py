import os


DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgres://quantclaw:quantclaw_secret@localhost:7532/quantclaw_db",
)

TORTOISE_ORM = {
    "connections": {"default": DATABASE_URL},
    "apps": {
        "models": {
            "models": ["quantclaw.models"],
            "default_connection": "default",
        }
    },
    "use_tz": False,
    "timezone": "Asia/Shanghai",
}
