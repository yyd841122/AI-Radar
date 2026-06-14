"""add login_attempts table for rate limiting

Revision ID: 9a1c2d3e4f50
Revises: fed59b3d6108
Create Date: 2026-06-13 18:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '9a1c2d3e4f50'
down_revision: Union[str, Sequence[str], None] = 'fed59b3d6108'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """新增 login_attempts 表用于登录端点限流。"""
    op.create_table(
        'login_attempts',
        sa.Column('dimension', sa.String(length=16), nullable=False),
        sa.Column('key_hash', sa.String(length=64), nullable=False),
        sa.Column('failure_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('window_started_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('blocked_until', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_failure_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('dimension', 'key_hash', name='uq_login_attempts_dimension_key'),
    )
    with op.batch_alter_table('login_attempts', schema=None) as batch_op:
        batch_op.create_index('ix_login_attempts_blocked_until', ['blocked_until'], unique=False)
        batch_op.create_index('ix_login_attempts_last_failure_at', ['last_failure_at'], unique=False)


def downgrade() -> None:
    """移除 login_attempts 表。"""
    with op.batch_alter_table('login_attempts', schema=None) as batch_op:
        batch_op.drop_index('ix_login_attempts_last_failure_at')
        batch_op.drop_index('ix_login_attempts_blocked_until')
    op.drop_table('login_attempts')
