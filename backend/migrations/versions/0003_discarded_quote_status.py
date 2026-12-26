"""Allow quotes to be discarded."""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

CONSTRAINT = "ck_quotes_status_valid"
OLD = "status IN ('pending', 'consumed', 'expired', 'price_changed')"
NEW = "status IN ('pending', 'consumed', 'expired', 'price_changed', 'discarded')"


def replace_constraint(condition: str) -> None:
    op.drop_constraint(op.f(CONSTRAINT), "quotes", type_="check")
    op.create_check_constraint(op.f(CONSTRAINT), "quotes", condition)


def upgrade() -> None:
    replace_constraint(NEW)


def downgrade() -> None:
    # `expired` is also final, so these quotes stay unusable.
    op.execute("UPDATE quotes SET status = 'expired' WHERE status = 'discarded'")
    replace_constraint(OLD)
