"""Store plan snapshots and revision lineage."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("plans", sa.Column("result", JSONB(none_as_null=True)))
    op.add_column("plans", sa.Column("parent_plan_id", sa.Uuid()))
    op.create_foreign_key(
        "fk_plans_parent_plan_id", "plans", "plans", ["parent_plan_id"], ["id"], ondelete="SET NULL",
    )
    op.create_index("ix_plans_parent_plan_id", "plans", ["parent_plan_id"])


def downgrade() -> None:
    op.drop_index("ix_plans_parent_plan_id", table_name="plans")
    op.drop_constraint("fk_plans_parent_plan_id", "plans", type_="foreignkey")
    op.drop_column("plans", "parent_plan_id")
    op.drop_column("plans", "result")
