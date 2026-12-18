import asyncpg
import asyncio

async def fix():
    conn = await asyncpg.connect('postgresql://postgres@localhost:5432/retail_copilot_test')
    # Rename column from metadata to chunk_metadata
    await conn.execute('ALTER TABLE knowledge_chunks RENAME COLUMN metadata TO chunk_metadata')
    print('Fixed column name')
    await conn.close()

asyncio.run(fix())