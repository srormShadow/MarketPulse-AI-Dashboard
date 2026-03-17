"""fix multitenant unique constraints

The baseline migration was stamped but never fully executed, so tables
are missing the multi-tenant unique constraints needed for ON CONFLICT
upserts.  This rebuilds both skus and sales tables with the correct
constraints using SQLite's copy-and-rename approach.

Revision ID: 11105a082f9a
Revises: b061dc69d000
Create Date: 2026-03-17 09:19:08.592531
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '11105a082f9a'
down_revision: Union[str, Sequence[str], None] = 'b061dc69d000'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_constraint(inspector, table: str, columns: set[str]) -> bool:
    for uq in inspector.get_unique_constraints(table):
        if set(uq["column_names"]) == columns:
            return True
    for idx in inspector.get_indexes(table):
        if idx.get("unique") and set(idx["column_names"]) == columns:
            return True
    return False


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    tables = inspector.get_table_names()

    need_skus = "skus" in tables and not _has_constraint(inspector, "skus", {"organization_id", "sku_id"})
    need_sales = "sales" in tables and not _has_constraint(inspector, "sales", {"organization_id", "date", "sku_id"})

    if not need_skus and not need_sales:
        return

    # Disable FK enforcement during rebuild
    conn.execute(sa.text("PRAGMA foreign_keys=OFF"))

    if need_skus:
        conn.execute(sa.text("""
            CREATE TABLE _skus_new (
                id INTEGER NOT NULL PRIMARY KEY,
                sku_id VARCHAR(64) NOT NULL,
                product_name VARCHAR(255) NOT NULL,
                category VARCHAR(100) NOT NULL,
                mrp FLOAT NOT NULL,
                cost FLOAT NOT NULL,
                current_inventory INTEGER NOT NULL,
                organization_id INTEGER REFERENCES organizations(id),
                data_source VARCHAR(32) NOT NULL DEFAULT 'csv',
                source_store_id INTEGER,
                external_id VARCHAR(128),
                CONSTRAINT uq_skus_org_sku UNIQUE (organization_id, sku_id)
            )
        """))
        conn.execute(sa.text("""
            INSERT INTO _skus_new
                (id, sku_id, product_name, category, mrp, cost,
                 current_inventory, organization_id, data_source,
                 source_store_id, external_id)
            SELECT id, sku_id, product_name, category, mrp, cost,
                   current_inventory, organization_id, data_source,
                   source_store_id, external_id
            FROM skus
        """))
        conn.execute(sa.text("DROP TABLE skus"))
        conn.execute(sa.text("ALTER TABLE _skus_new RENAME TO skus"))
        conn.execute(sa.text("CREATE INDEX ix_skus_sku_id ON skus (sku_id)"))
        conn.execute(sa.text("CREATE INDEX ix_skus_category ON skus (category)"))
        conn.execute(sa.text("CREATE INDEX ix_skus_organization_id ON skus (organization_id)"))
        conn.execute(sa.text("CREATE INDEX ix_skus_org_category ON skus (organization_id, category)"))
        conn.execute(sa.text("CREATE INDEX ix_skus_source ON skus (data_source, source_store_id)"))
        conn.execute(sa.text("CREATE INDEX ix_skus_external_id ON skus (external_id)"))

    if need_sales:
        conn.execute(sa.text("""
            CREATE TABLE _sales_new (
                id INTEGER NOT NULL PRIMARY KEY,
                date DATE NOT NULL,
                sku_id VARCHAR(64) NOT NULL,
                units_sold INTEGER NOT NULL,
                organization_id INTEGER REFERENCES organizations(id),
                data_source VARCHAR(32) NOT NULL DEFAULT 'csv',
                source_store_id INTEGER,
                external_id VARCHAR(128),
                CONSTRAINT uq_sales_org_date_sku UNIQUE (organization_id, date, sku_id),
                CONSTRAINT fk_sales_org_sku FOREIGN KEY(organization_id, sku_id)
                    REFERENCES skus(organization_id, sku_id) ON DELETE CASCADE
            )
        """))
        conn.execute(sa.text("""
            INSERT INTO _sales_new
                (id, date, sku_id, units_sold, organization_id,
                 data_source, source_store_id, external_id)
            SELECT id, date, sku_id, units_sold, organization_id,
                   data_source, source_store_id, external_id
            FROM sales
        """))
        conn.execute(sa.text("DROP TABLE sales"))
        conn.execute(sa.text("ALTER TABLE _sales_new RENAME TO sales"))
        conn.execute(sa.text("CREATE INDEX ix_sales_date ON sales (date)"))
        conn.execute(sa.text("CREATE INDEX ix_sales_sku_id ON sales (sku_id)"))
        conn.execute(sa.text("CREATE INDEX ix_sales_organization_id ON sales (organization_id)"))
        conn.execute(sa.text("CREATE INDEX ix_sales_org_date ON sales (organization_id, date)"))
        conn.execute(sa.text("CREATE INDEX ix_sales_source ON sales (data_source, source_store_id)"))
        conn.execute(sa.text("CREATE INDEX ix_sales_external_id ON sales (external_id)"))

    conn.execute(sa.text("PRAGMA foreign_keys=ON"))


def downgrade() -> None:
    conn = op.get_bind()
    conn.execute(sa.text("PRAGMA foreign_keys=OFF"))

    # Rebuild sales with old constraint
    conn.execute(sa.text("""
        CREATE TABLE _sales_old (
            id INTEGER NOT NULL PRIMARY KEY,
            date DATE NOT NULL,
            sku_id VARCHAR(64) NOT NULL,
            units_sold INTEGER NOT NULL,
            organization_id INTEGER REFERENCES organizations(id),
            data_source VARCHAR(32) NOT NULL DEFAULT 'csv',
            source_store_id INTEGER,
            external_id VARCHAR(128),
            CONSTRAINT uq_sales_date_sku UNIQUE (date, sku_id),
            FOREIGN KEY(sku_id) REFERENCES skus(sku_id) ON DELETE CASCADE
        )
    """))
    conn.execute(sa.text("""
        INSERT INTO _sales_old SELECT id, date, sku_id, units_sold,
            organization_id, data_source, source_store_id, external_id FROM sales
    """))
    conn.execute(sa.text("DROP TABLE sales"))
    conn.execute(sa.text("ALTER TABLE _sales_old RENAME TO sales"))

    # Rebuild skus with old unique index
    conn.execute(sa.text("""
        CREATE TABLE _skus_old (
            id INTEGER NOT NULL PRIMARY KEY,
            sku_id VARCHAR(64) NOT NULL,
            product_name VARCHAR(255) NOT NULL,
            category VARCHAR(100) NOT NULL,
            mrp FLOAT NOT NULL,
            cost FLOAT NOT NULL,
            current_inventory INTEGER NOT NULL,
            organization_id INTEGER REFERENCES organizations(id),
            data_source VARCHAR(32) NOT NULL DEFAULT 'csv',
            source_store_id INTEGER,
            external_id VARCHAR(128)
        )
    """))
    conn.execute(sa.text("""
        INSERT INTO _skus_old SELECT id, sku_id, product_name, category, mrp,
            cost, current_inventory, organization_id, data_source,
            source_store_id, external_id FROM skus
    """))
    conn.execute(sa.text("DROP TABLE skus"))
    conn.execute(sa.text("ALTER TABLE _skus_old RENAME TO skus"))
    conn.execute(sa.text("CREATE UNIQUE INDEX ix_skus_sku_id ON skus (sku_id)"))

    conn.execute(sa.text("PRAGMA foreign_keys=ON"))
