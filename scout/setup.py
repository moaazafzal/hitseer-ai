"""First-run setup: database, migrations, seeds, admin account."""
from __future__ import annotations

from psycopg import sql

from . import auth, config, db
from .analysis import publishers, tags

# Read-only role used by the MCP `run_sql` tool and the AI playground. No access to users, API keys, alert
# webhooks or AI prompts.
READER_ROLE = "aquascout_reader"
READER_TABLES = (
    "apps", "developers", "publishers", "app_snapshots", "app_versions", "app_events", "chart_runs", "reviews", "tags",
    "app_tag_sources", "publisher_evidence", "app_ads_txt", "xray_reports", "xray_sdks", "ad_creatives", "ad_searches",
    "google_advertisers", "google_advertiser_studios", "ideas", "radar_days", "opportunities", "job_runs", "source_health", "discovery_queue",
)


def ensure_reader(c) -> None:
    exists = c.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (READER_ROLE,)).fetchone()
    if not exists:
        c.execute(sql.SQL("CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT").format(sql.Identifier(READER_ROLE)))
        c.execute(sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(sql.Identifier(READER_ROLE)))
        c.execute(sql.SQL("ALTER ROLE {} SET statement_timeout = '20s'").format(sql.Identifier(READER_ROLE)))
    dbname = c.execute("SELECT current_database()").fetchone()
    dbname = next(iter(dbname.values())) if isinstance(dbname, dict) else dbname[0]
    c.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(dbname), sql.Identifier(READER_ROLE)))
    c.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(sql.Identifier(READER_ROLE)))
    c.execute(sql.SQL("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {}").format(sql.Identifier(READER_ROLE)))
    for t in READER_TABLES:
        c.execute(sql.SQL("GRANT SELECT ON {} TO {}").format(sql.Identifier(t), sql.Identifier(READER_ROLE)))


def init(database_url: str | None = None, quiet: bool = False) -> dict:
    target = database_url or db.url()
    db.ensure_database(target)
    if database_url:
        db.use_database(database_url)
    applied = db.migrate()
    with db.conn() as c:
        tags.seed(c)
        publishers.seed(c)
        ensure_reader(c)
    generated = auth.ensure_admin(config.ADMIN_USER, config.ADMIN_PASSWORD or None)
    if generated:
        pw_file = config.DATA_DIR / "admin-password.txt"
        pw_file.write_text(f"user: {config.ADMIN_USER}\npassword: {generated}\n")
        pw_file.chmod(0o600)
    out = {"database": target, "migrations_applied": applied, "admin_created": bool(generated)}
    if generated and not quiet:
        out["admin_password_file"] = str(config.DATA_DIR / "admin-password.txt")
    return out
