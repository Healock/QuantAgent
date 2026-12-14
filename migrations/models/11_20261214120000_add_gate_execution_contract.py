from tortoise import BaseDBAsyncClient

from quantagent.core.gate_execution_schema import GATE_EXECUTION_DDL


async def upgrade(db: BaseDBAsyncClient) -> str:
    return ";\n".join(GATE_EXECUTION_DDL) + ";"


async def downgrade(db: BaseDBAsyncClient) -> str:
    raise RuntimeError("Roll back the application with the execution audit preserved.")
