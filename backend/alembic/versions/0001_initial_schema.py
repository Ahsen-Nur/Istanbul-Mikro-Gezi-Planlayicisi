"""Create the initial PostgreSQL schema."""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = '0001'
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'places',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('source', sa.String(length=100), nullable=False),
        sa.Column('external_id', sa.String(length=255), nullable=False),
        sa.Column('source_url', sa.Text(), nullable=True),
        sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('name', sa.String(length=255), nullable=False),
        sa.Column('category', sa.String(length=100), nullable=False),
        sa.Column('latitude', sa.Double(), nullable=False),
        sa.Column('longitude', sa.Double(), nullable=False),
        sa.Column('address', sa.Text(), nullable=True),
        sa.Column('opening_hours', postgresql.JSONB(none_as_null=True), nullable=True),
        sa.Column('opening_hours_source', sa.Text(), nullable=True),
        sa.Column('opening_hours_verified_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('admission_fee', postgresql.JSONB(none_as_null=True), nullable=True),
        sa.Column('admission_fee_source', sa.Text(), nullable=True),
        sa.Column('admission_fee_verified_at', sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint('latitude BETWEEN -90 AND 90', name='ck_places_latitude'),
        sa.CheckConstraint('longitude BETWEEN -180 AND 180', name='ck_places_longitude'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('source', 'external_id', name='uq_places_source_external_id'),
    )
    op.create_index('ix_places_category', 'places', ['category'])
    op.create_table(
        'plans',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('request_text', sa.Text(), nullable=False),
        sa.Column('preferences', postgresql.JSONB(none_as_null=True), nullable=True),
        sa.Column('status', sa.String(length=24), server_default='pending', nullable=False),
        sa.Column('estimated_duration_minutes', sa.Integer(), nullable=True),
        sa.Column('estimated_cost', sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column('currency', sa.String(length=3), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("status IN ('pending', 'ready', 'partial', 'failed')", name='ck_plans_status'),
        sa.CheckConstraint('(estimated_cost IS NULL) = (currency IS NULL)', name='ck_plans_cost_currency'),
        sa.CheckConstraint('estimated_cost >= 0', name='ck_plans_estimated_cost'),
        sa.CheckConstraint('estimated_duration_minutes >= 0', name='ck_plans_estimated_duration'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_table(
        'agent_runs',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('plan_id', sa.Uuid(), nullable=False),
        sa.Column('status', sa.String(length=24), server_default='running', nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('error_code', sa.String(length=100), nullable=True),
        sa.Column('error_summary', sa.String(length=500), nullable=True),
        sa.Column('iteration_count', sa.Integer(), server_default='0', nullable=False),
        sa.CheckConstraint(
            "status IN ('running', 'succeeded', 'failed', 'cancelled')",
            name='ck_agent_runs_status',
        ),
        sa.CheckConstraint('finished_at >= started_at', name='ck_agent_runs_time_order'),
        sa.CheckConstraint('iteration_count >= 0', name='ck_agent_runs_iteration_count'),
        sa.ForeignKeyConstraint(['plan_id'], ['plans.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_agent_runs_plan_started', 'agent_runs', ['plan_id', 'started_at'])
    op.create_table(
        'plan_stops',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('plan_id', sa.Uuid(), nullable=False),
        sa.Column('place_id', sa.Uuid(), nullable=False),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.Column('arrive_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('depart_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('visit_duration_minutes', sa.Integer(), nullable=False),
        sa.Column('inbound_route_summary', postgresql.JSONB(none_as_null=True), nullable=True),
        sa.CheckConstraint('depart_at >= arrive_at', name='ck_plan_stops_schedule_order'),
        sa.CheckConstraint('position > 0', name='ck_plan_stops_position'),
        sa.CheckConstraint('visit_duration_minutes >= 0', name='ck_plan_stops_visit_duration'),
        sa.ForeignKeyConstraint(['place_id'], ['places.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['plan_id'], ['plans.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('plan_id', 'position', name='uq_plan_stops_plan_position'),
    )
    op.create_index('ix_plan_stops_place_id', 'plan_stops', ['place_id'])
    op.create_table(
        'tool_calls',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('agent_run_id', sa.Uuid(), nullable=False),
        sa.Column('tool_name', sa.String(length=255), nullable=False),
        sa.Column('status', sa.String(length=24), server_default='running', nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('duration_ms', sa.Integer(), nullable=True),
        sa.Column('result_summary', sa.String(length=500), nullable=True),
        sa.CheckConstraint(
            "status IN ('running', 'succeeded', 'failed', 'cancelled')",
            name='ck_tool_calls_status',
        ),
        sa.CheckConstraint('duration_ms >= 0', name='ck_tool_calls_duration'),
        sa.ForeignKeyConstraint(['agent_run_id'], ['agent_runs.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_tool_calls_run_started', 'tool_calls', ['agent_run_id', 'started_at'])


def downgrade() -> None:
    op.drop_table('tool_calls')
    op.drop_table('plan_stops')
    op.drop_table('agent_runs')
    op.drop_table('plans')
    op.drop_table('places')
