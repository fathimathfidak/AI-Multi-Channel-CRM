"""Persist each lead's current Sales Person assignment."""

from alembic import op
import sqlalchemy as sa


revision = "20261126_42"
down_revision = "20261119_41"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "leads",
        sa.Column("assigned_to_salesperson_id", sa.Integer(), nullable=True),
        schema="public",
    )
    op.create_foreign_key(
        "fk_leads_assigned_to_salesperson",
        "leads",
        "users",
        ["assigned_to_salesperson_id"],
        ["user_id"],
        source_schema="public",
        referent_schema="public",
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_leads_assigned_to_salesperson_id",
        "leads",
        ["assigned_to_salesperson_id"],
        schema="public",
    )
    op.execute(
        """
        UPDATE public.leads AS lead
        SET assigned_to_salesperson_id = (
            SELECT assignment.user_id
            FROM public.lead_assignments AS assignment
            WHERE assignment.lead_id = lead.lead_id
              AND assignment.unassigned_at IS NULL
            ORDER BY assignment.assigned_at DESC NULLS LAST,
                     assignment.id DESC
            LIMIT 1
        )
        """
    )
    op.execute(
        """
        DO $migration_validation$
        BEGIN
            IF EXISTS (
                SELECT 1
                FROM public.leads AS lead
                WHERE lead.assigned_to_salesperson_id IS DISTINCT FROM (
                    SELECT assignment.user_id
                    FROM public.lead_assignments AS assignment
                    WHERE assignment.lead_id = lead.lead_id
                      AND assignment.unassigned_at IS NULL
                    ORDER BY assignment.assigned_at DESC NULLS LAST,
                             assignment.id DESC
                    LIMIT 1
                )
            ) THEN
                RAISE EXCEPTION
                    'assigned_to_salesperson_id backfill validation failed';
            END IF;
        END
        $migration_validation$;
        """
    )


def downgrade() -> None:
    op.drop_index(
        "ix_leads_assigned_to_salesperson_id",
        table_name="leads",
        schema="public",
    )
    op.drop_constraint(
        "fk_leads_assigned_to_salesperson",
        "leads",
        type_="foreignkey",
        schema="public",
    )
    op.drop_column(
        "leads",
        "assigned_to_salesperson_id",
        schema="public",
    )
