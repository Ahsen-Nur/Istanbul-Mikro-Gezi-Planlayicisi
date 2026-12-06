"""Store independently sourced accessibility observations for places."""

import sqlalchemy as sa

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("places", sa.Column("wheelchair_accessible", sa.Boolean(), nullable=True))
    op.add_column("places", sa.Column("wheelchair_accessible_source", sa.Text(), nullable=True))
    op.add_column(
        "places", sa.Column("wheelchair_accessible_verified_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("places", "wheelchair_accessible_verified_at")
    op.drop_column("places", "wheelchair_accessible_source")
    op.drop_column("places", "wheelchair_accessible")
