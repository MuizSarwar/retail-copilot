"""Enable pgvector extension

Revision ID: 0001_enable_pgvector
Revises: 
Create Date: 2026-11-25 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0001_enable_pgvector"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Enable the pgvector extension in PostgreSQL.

    Uses a DO block to gracefully handle the case where pgvector is not
    installed on the system. Tables that don't use vector columns will
    still work without the extension.
    """
    op.execute("""
        DO $$
        BEGIN
            CREATE EXTENSION IF NOT EXISTS vector;
        EXCEPTION
            WHEN others THEN
                RAISE NOTICE 'pgvector extension not available, skipping';
        END
        $$;
    """)


def downgrade() -> None:
    """Disable the pgvector extension (only if no columns depend on it)."""
    op.execute("DROP EXTENSION IF EXISTS vector")
