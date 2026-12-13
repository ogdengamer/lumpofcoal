"""Occasions without a year ("Open", for gifts bought before knowing who for)

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-13
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0009'
down_revision: Union[str, None] = '0008'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # A plain ADD COLUMN: no rebuild of occasion_types.
    with op.batch_alter_table('occasion_types') as batch:
        batch.add_column(sa.Column('yearly', sa.Boolean(), server_default='1', nullable=False))
    # Rebuilds occasions (SQLite can't drop NOT NULL); gifts point at it, which
    # is safe because env.py turns foreign keys off while migrating.
    with op.batch_alter_table('occasions', recreate='always') as batch:
        batch.alter_column('year', existing_type=sa.Integer(), nullable=True)


def downgrade() -> None:
    # A yearless occasion gets a year its type doesn't use yet (normally this year),
    # so the "one per type and year" rule still holds.
    op.execute("UPDATE occasions SET year = COALESCE("
               "(SELECT MAX(o.year) + 1 FROM occasions o WHERE o.type_id = occasions.type_id), "
               "CAST(strftime('%Y', 'now') AS INTEGER)) WHERE year IS NULL")
    with op.batch_alter_table('occasions', recreate='always') as batch:
        batch.alter_column('year', existing_type=sa.Integer(), nullable=False)
    # Dropping a column rebuilds the table, and reflection skips its unnamed checks.
    checks = (sa.CheckConstraint("(date_rule = 'fixed') = (month IS NOT NULL AND day IS NOT NULL)"),
              sa.CheckConstraint("date_rule IN ('fixed', 'easter', 'birthday', 'none')"))
    with op.batch_alter_table('occasion_types', table_args=checks) as batch:
        batch.drop_column('yearly')
