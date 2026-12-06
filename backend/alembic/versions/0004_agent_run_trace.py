"""Store bounded, redacted agent decision traces."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agent_runs", sa.Column("agent_trace", JSONB(none_as_null=True), nullable=True))


def downgrade() -> None:
    op.drop_column("agent_runs", "agent_trace")
