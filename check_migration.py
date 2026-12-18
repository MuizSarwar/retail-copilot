import asyncpg
import asyncio

async def test():
    try:
        conn = await asyncpg.connect('postgresql://postgres@localhost:5432/retail_copilot')
        result = await conn.fetch("SELECT version_num FROM alembic_version")
        print('Current version:', [r[0] for r in result])
        result = await conn.fetch("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        print('Tables:', [r[0] for r in result])
        await conn.close()
    except Exception as e:
        print('Error:', e)

asyncio.run(test())