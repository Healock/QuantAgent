import os


DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgres://quantagent:quantagent_secret@localhost:7532/quantagent_db",
)

TORTOISE_ORM = {
    "connections": {"default": DATABASE_URL},
    "apps": {
        "models": {
            "models": ["quantagent.models"],
            "default_connection": "default",
        }
    },
    "use_tz": False,
    "timezone": "Asia/Shanghai",
}
