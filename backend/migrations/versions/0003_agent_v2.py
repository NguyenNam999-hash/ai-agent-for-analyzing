"""Add v2 multi-agent persistence fields, evidence provenance and run events.

Revision ID: 0003_agent_v2
Revises: 0002_analytics_agent
Create Date: 2026-12-27 00:00:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0003_agent_v2"
down_revision: Union[str, None] = "0002_analytics_agent"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("analytics_runs", sa.Column("graph_version", sa.String(length=32), nullable=True))
    op.add_column("analytics_runs", sa.Column("agents_version", sa.String(length=32), nullable=True))
    op.add_column("analytics_runs", sa.Column("guardrails_version", sa.String(length=32), nullable=True))
    op.add_column("analytics_runs", sa.Column("current_agent", sa.String(length=48), nullable=True))
    op.add_column(
        "analytics_runs",
        sa.Column("model_call_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.add_column(
        "analytics_runs",
        sa.Column("repair_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.add_column(
        "analytics_runs",
        sa.Column("followup_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.add_column("analytics_runs", sa.Column("quality_verdict", sa.String(length=16), nullable=True))
    op.add_column("analytics_runs", sa.Column("langfuse_trace_id", sa.String(length=128), nullable=True))

    op.add_column("analytics_evidence", sa.Column("agent_name", sa.String(length=48), nullable=True))
    op.add_column("analytics_evidence", sa.Column("node_name", sa.String(length=48), nullable=True))

    op.create_table(
        "analytics_run_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=32), nullable=False),
        sa.Column("node_name", sa.String(length=48), nullable=True),
        sa.Column("agent_name", sa.String(length=48), nullable=True),
        sa.Column("code", sa.String(length=64), nullable=True),
        sa.Column("decision", sa.String(length=24), nullable=True),
        sa.Column("severity", sa.String(length=16), nullable=True),
        sa.Column("payload", sa.JSON(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("elapsed_ms", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["analytics_runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_analytics_run_events_run_seq",
        "analytics_run_events",
        ["run_id", "seq"],
        unique=True,
    )
    op.create_index(
        "ix_analytics_run_events_event_type_created_at",
        "analytics_run_events",
        ["event_type", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_analytics_run_events_event_type_created_at", table_name="analytics_run_events")
    op.drop_index("ix_analytics_run_events_run_seq", table_name="analytics_run_events")
    op.drop_table("analytics_run_events")
    op.drop_column("analytics_evidence", "node_name")
    op.drop_column("analytics_evidence", "agent_name")
    op.drop_column("analytics_runs", "langfuse_trace_id")
    op.drop_column("analytics_runs", "quality_verdict")
    op.drop_column("analytics_runs", "followup_count")
    op.drop_column("analytics_runs", "repair_count")
    op.drop_column("analytics_runs", "model_call_count")
    op.drop_column("analytics_runs", "current_agent")
    op.drop_column("analytics_runs", "guardrails_version")
    op.drop_column("analytics_runs", "agents_version")
    op.drop_column("analytics_runs", "graph_version")
