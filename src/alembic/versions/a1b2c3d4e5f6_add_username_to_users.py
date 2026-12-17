"""add username to users

Revision ID: a1b2c3d4e5f6
Revises: f4c2a7d1b8e3
Create Date: 2026-12-17
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a1b2c3d4e5f6"
down_revision: Union[str, Sequence[str], None] = "f4c2a7d1b8e3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("username", sa.String(), nullable=True))
    op.execute(
        sa.text(
            "UPDATE users "
            "SET username = split_part(email, '@', 1) || '_' || substr(replace(id::text, '-', ''), 1, 8)"
        )
    )
    op.alter_column("users", "username", existing_type=sa.String(), nullable=False)
    op.create_index(op.f("ix_users_username"), "users", ["username"], unique=True)


def downgrade() -> None:
    op.drop_index(op.f("ix_users_username"), table_name="users")
    op.drop_column("users", "username")
