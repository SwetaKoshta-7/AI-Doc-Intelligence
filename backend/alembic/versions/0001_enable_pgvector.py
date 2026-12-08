"""enable pgvector extension

Revision ID: 0001
Revises:
Create Date: 2026-12-06

PostgreSQL full-text search is built in and needs no extension.
pgvector provides the `vector` column type and similarity operators used for
embeddings in Stage 7.
"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")


def downgrade() -> None:
    op.execute("DROP EXTENSION IF EXISTS vector")