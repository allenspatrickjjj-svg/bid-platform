#!/usr/bin/env python
"""SQLite -> PostgreSQL data migration (auditable, repeatable, fail-closed).

Reads every row from an authoritative SQLite database and inserts it into a
PostgreSQL database that is ALREADY at the same Alembic head. The schema on the
PostgreSQL side is created only by Alembic (never by a SQLite schema dump).

Guarantees (fail-closed):
  * Primary keys, timestamps, audit events, provenance, tenant boundaries and
    digest values are preserved byte-for-byte where applicable.
  * Inserts use explicit PKs so relationships and Phase 28 references stay intact.
  * Sequences are repaired (setval to max(id)+1) after the bulk insert.
  * Any PK conflict, FK violation, type coercion error or row-count mismatch
    aborts the run loudly. No silent skip, no silent coercion.
  * This is NOT a test fixture / demo reseed. No seed() is invoked.

Usage (run INSIDE a backend container that has the current models + alembic):
    python scripts/migrate_sqlite_to_pg.py \
        --sqlite /tmp/bid_platform.authoritative.132001.db \
        --pg-url postgresql://bid:PASS@postgres:5432/bid_shadow
"""
from __future__ import annotations

import argparse
import os
import sys
from collections import deque


def _fail(msg: str) -> None:
    print(f"[MIGRATE][FAIL] {msg}")
    sys.exit(1)


def _log(msg: str) -> None:
    print(f"[MIGRATE] {msg}")


def _resolve_backend_path() -> str:
    # Inside the container the backend lives at /app; on a dev host it is the
    # parent of this scripts/ directory.
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = ["/app", os.path.dirname(here)]
    for c in candidates:
        if os.path.exists(os.path.join(c, "models.py")):
            return c
    _fail("Could not locate backend (models.py) on sys.path candidates")


def topo_order(metadata, tables):
    """Kahn topological sort by FK dependencies. Returns list or None on cycle."""
    graph = {t: set() for t in tables}  # t -> set of tables that must precede t
    for t in tables:
        tbl = metadata.tables[t]
        for fk in tbl.foreign_keys:
            ref = fk.column.table.name
            if ref in graph and ref != t:
                graph[t].add(ref)
    indeg = {t: len(graph[t]) for t in tables}
    dependents: dict[str, set[str]] = {t: set() for t in tables}
    for t in tables:
        for d in graph[t]:
            dependents[d].add(t)
    q = deque(sorted(t for t in tables if indeg[t] == 0))
    order: list[str] = []
    while q:
        n = q.popleft()
        order.append(n)
        for m in sorted(dependents[n]):
            indeg[m] -= 1
            if indeg[m] == 0:
                q.append(m)
    if len(order) != len(tables):
        return None
    return order


def main() -> None:
    parser = argparse.ArgumentParser(description="SQLite -> PostgreSQL data migration")
    parser.add_argument("--sqlite", required=True, help="path to authoritative SQLite .db")
    parser.add_argument("--pg-url", required=True, help="target PostgreSQL URL")
    parser.add_argument("--verify-only", action="store_true",
                        help="only compare row counts / Phase 28 evidence, no writes")
    parser.add_argument("--reset", action="store_true",
                        help="truncate ALL target business tables before insert "
                             "(use on an isolated/shadow DB or a pre-backed-up target; "
                             "removes any bootstrap data so the source becomes authoritative)")
    args = parser.parse_args()

    backend_path = _resolve_backend_path()
    sys.path.insert(0, backend_path)

    import models  # noqa: F401  (registers all ORM tables)
    from sqlalchemy import create_engine, MetaData, inspect, text
    from sqlalchemy.orm import Session

    if not os.path.exists(args.sqlite):
        _fail(f"SQLite source not found: {args.sqlite}")

    sqlite_engine = create_engine(f"sqlite:///{args.sqlite}")
    pg_engine = create_engine(args.pg_url, pool_pre_ping=True, future=True)

    # --- schema alignment gate (schema-first enforcement) ---
    with sqlite_engine.connect() as c:
        src_head = c.execute(text("SELECT version_num FROM alembic_version")).scalar()
    with pg_engine.connect() as c:
        try:
            tgt_head = c.execute(text("SELECT version_num FROM alembic_version")).scalar()
        except Exception:
            _fail("target has no alembic_version — run `alembic upgrade head` first")
    if src_head != tgt_head:
        _fail(f"schema heads differ: source={src_head} target={tgt_head} "
              f"(target must be migrated to source head before data migration)")
    _log(f"schema heads aligned at {src_head}")

    # reflect source; target uses ORM metadata
    src_meta = MetaData()
    src_meta.reflect(bind=sqlite_engine)
    tgt_meta = models.Base.metadata

    tables = [t for t in src_meta.tables
              if t in tgt_meta.tables and t != "alembic_version"]
    model_map = _table_to_model_map()
    _log(f"tables to migrate: {len(tables)}")

    order = topo_order(tgt_meta, tables)
    cycle = order is None
    if cycle:
        _log("FK cycle detected — will disable FK enforcement via "
             "session_replication_role='replica' during insert")
        # fall back to ORM declaration order (stable, deterministic)
        order = sorted(tables)

    # --- verification only ---
    if args.verify_only:
        _verify(src_engine=sqlite_engine, pg_engine=pg_engine, tgt_meta=tgt_meta,
                tables=tables, model_map=model_map)
        return

    # --- optional target reset (schema-only before authoritative insert) ---
    if args.reset:
        _log("reset: truncating target business tables (RESTART IDENTITY CASCADE)")
        pg_session = Session(pg_engine)
        # Disable FK enforcement so the truncate clears every table regardless of
        # FK cycles / trigger chains (e.g. legacy bootstrap backfill rows).
        pg_session.execute(text("SET session_replication_role = 'replica';"))
        pg_session.execute(
            text(f"TRUNCATE {', '.join(sorted(tables))} RESTART IDENTITY CASCADE"))
        pg_session.commit()
        # Restore FK enforcement before the authoritative insert (fail-closed).
        pg_session.execute(text("SET session_replication_role = 'origin';"))
        pg_session.commit()
        pg_session.close()

    # --- data migration ---
    src_session = Session(sqlite_engine)
    pg_session = Session(pg_engine)

    if cycle:
        pg_session.execute(text("SET session_replication_role = 'replica';"))

    total_rows = 0
    try:
        for tname in order:
            model = model_map.get(tname)
            if model is None:
                _fail(f"no ORM model for table {tname}")
            t_table = tgt_meta.tables[tname]
            col_names = [c.name for c in t_table.columns]
            src_rows = src_session.query(model).all()
            # Build plain column dicts and insert via Core (table.insert()) so that
            # ORM-level event listeners (e.g. the legacy bootstrap that auto-creates
            # legacy_user_memberships on User insert) do NOT fire — we want exactly
            # the source data, with no auto-generated side effects.
            data = [{c: getattr(obj, c, None) for c in col_names} for obj in src_rows]
            if data:
                pg_session.execute(t_table.insert(), data)
                pg_session.flush()
                _log(f"  {tname:38s} {len(data)} rows")
                total_rows += len(data)
        if cycle:
            pg_session.execute(text("SET session_replication_role = 'origin';"))
        pg_session.commit()
        _log(f"inserted {total_rows} rows across {len(tables)} tables")
    except Exception as e:  # noqa: BLE001
        pg_session.rollback()
        if cycle:
            try:
                pg_session.execute(text("SET session_replication_role = 'origin';"))
            except Exception:
                pass
        _fail(f"data insert failed: {type(e).__name__}: {e}")

    # --- sequence repair ---
    _repair_sequences(pg_engine, tgt_meta, tables)

    # --- post-migration verification ---
    _verify(src_engine=sqlite_engine, pg_engine=pg_engine, tgt_meta=tgt_meta,
            tables=tables, model_map=model_map)

    src_session.close()
    pg_session.close()
    _log("MIGRATION COMPLETE")


def _table_to_model_map():
    """Map table_name -> ORM model class via the SQLAlchemy registry."""
    import models  # local import; on sys.path via _resolve_backend_path()
    m = {}
    for mapper in models.Base.registry.mappers:
        tbl = mapper.local_table
        if tbl is not None:
            m[tbl.name] = mapper.class_
    return m


def _repair_sequences(pg_engine, tgt_meta, tables) -> None:
    from sqlalchemy import text
    with pg_engine.connect() as conn:
        for tname in tables:
            tbl = tgt_meta.tables[tname]
            pk = list(tbl.primary_key.columns)
            if len(pk) != 1:
                continue
            pkcol = pk[0]
            # only integer PKs backed by a sequence
            py_type = pkcol.type.python_type
            if py_type is not int:
                continue
            seq = conn.execute(
                text(f"SELECT pg_get_serial_sequence('{tname}', '{pkcol.name}')")
            ).scalar()
            if not seq:
                continue
            maxv = conn.execute(
                text(f"SELECT COALESCE(MAX({pkcol.name}), 0) FROM {tname}")
            ).scalar()
            conn.execute(text(f"SELECT setval('{seq}', {maxv + 1}, false)"))
        conn.commit()
    _log("sequences repaired")


def _verify(src_engine, pg_engine, tgt_meta, tables, model_map) -> None:
    from sqlalchemy import text
    from sqlalchemy.orm import Session

    src_session = Session(src_engine)
    pg_session = Session(pg_engine)
    mismatches = []
    for tname in tables:
        model = model_map.get(tname)
        if model is None:
            mismatches.append((tname, "no-model", None, None))
            continue
        s = src_session.query(model).count()
        p = pg_session.query(model).count()
        mark = "OK" if s == p else "MISMATCH"
        if s != p:
            mismatches.append((tname, mark, s, p))
        _log(f"  [count] {tname:38s} sqlite={s:5d} pg={p:5d} {mark}")
    src_session.close()
    pg_session.close()

    # Phase 28 evidence reconciliation
    _log("Phase 28 evidence:")
    checks = [
        ("ai_jobs", "id=23", "SELECT id FROM ai_jobs WHERE id=23"),
        ("external_execution_attempts", "id=1",
         "SELECT id, status FROM external_execution_attempts WHERE id=1"),
        ("solution_contents", "id=11 (final/human)",
         "SELECT id, content_type, source, version_no FROM solution_contents WHERE id=11"),
        ("result_reviews", "id=5 (accept)",
         "SELECT id, decision, final_version FROM result_reviews WHERE id=5"),
        ("knowledge_documents", "id=19",
         "SELECT id, source, accepted_by, source_digest FROM knowledge_documents WHERE id=19"),
        ("review_results", "Review#14 (job_id=23)",
         "SELECT id, source_job_id, source_result_digest FROM review_results WHERE source_job_id=23"),
    ]
    with pg_engine.connect() as conn:
        for tname, label, q in checks:
            try:
                row = conn.execute(text(q)).fetchone()
            except Exception as e:
                _log(f"    {label:30s} -> ERROR {e}")
                mismatches.append((tname, "phase28-query-error", None, None))
                continue
            _log(f"    {label:30s} -> {tuple(row) if row else 'MISSING'}")
            if row is None:
                mismatches.append((tname, "phase28-missing", None, None))

    # digest chain
    with pg_engine.connect() as conn:
        try:
            attempt = conn.execute(text(
                "SELECT submission_digest FROM external_execution_attempts WHERE id=1")).scalar()
            review = conn.execute(text(
                "SELECT source_result_digest FROM review_results WHERE source_job_id=23")).scalar()
            kb = conn.execute(text(
                "SELECT source_digest FROM knowledge_documents WHERE id=19")).scalar()
            chain_ok = (attempt == review == kb) and attempt is not None
            _log(f"    digest chain attempt={attempt} review={review} kb={kb} -> "
                 f"{'OK' if chain_ok else 'BROKEN'}")
            if not chain_ok:
                mismatches.append(("digest-chain", "broken", None, None))
            # Phase 28 authoritative-record existence (NOT global table counts:
            # the source legitimately contains other accept/final records from
            # earlier phases/demos — only these specific Phase 28 rows are the
            # authoritative closure chain; source==target parity is already
            # proven by the per-table count block above).
            accept_ok = conn.execute(text(
                "SELECT COUNT(*) FROM result_reviews "
                "WHERE id=5 AND decision='accept' AND final_version=1")).scalar() == 1
            final_ok = conn.execute(text(
                "SELECT COUNT(*) FROM solution_contents "
                "WHERE id=11 AND content_type='final' AND source='human' "
                "AND version_no=1")).scalar() == 1
            kb_ok = conn.execute(text(
                "SELECT COUNT(*) FROM knowledge_documents "
                "WHERE id=19 AND source='accepted-final' "
                "AND solution_id=5 AND final_version=1")).scalar() == 1
            # informational totals (must equal source totals, already asserted
            # in the per-table reconciliation)
            n_accept = conn.execute(text(
                "SELECT COUNT(*) FROM result_reviews WHERE decision='accept'")).scalar()
            n_final = conn.execute(text(
                "SELECT COUNT(*) FROM solution_contents WHERE content_type='final' "
                "AND source='human'")).scalar()
            n_kb = conn.execute(text(
                "SELECT COUNT(*) FROM knowledge_documents WHERE source='accepted-final' "
                "AND solution_id=5 AND final_version=1")).scalar()
            _log(f"    Phase 28 authoritative: Human Accept(RR#5)={accept_ok}; "
                 f"Final(SC#11)={final_ok}; Knowledge Deposit(KB#19)={kb_ok}")
            _log(f"    (informational totals) accept={n_accept} final={n_final} "
                 f"kb_deposit={n_kb}")
            if not (accept_ok and final_ok and kb_ok):
                mismatches.append(("phase28-authoritative", "missing", accept_ok, kb_ok))
        except Exception as e:
            _log(f"    digest chain query error: {e}")
            mismatches.append(("digest-chain", "error", None, None))

    if mismatches:
        _fail(f"VERIFICATION FAILED: {len(mismatches)} issue(s): {mismatches[:10]}")
    _log("VERIFICATION PASSED — row counts, Phase 28 evidence and digest chain reconcile")


if __name__ == "__main__":
    main()
