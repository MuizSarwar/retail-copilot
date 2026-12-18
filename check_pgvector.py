import asyncpg
import asyncio

async def test():
    try:
        conn = await asyncpg.connect('postgresql://postgres@localhost:5432/postgres')
        result = await conn.fetch("SELECT * FROM pg_available_extensions WHERE name = 'vector'")
        print('pgvector available:', len(result) > 0)
        for r in result:
            print(' ', dict(r))
        await conn.close()
    except Exception as e:
        print('Error:', e)

asyncio.run(test())