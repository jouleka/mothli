"""Record each identity's canonical address and its worth where no sign-in has yet (ADR 0054).

ADR 0050 records them at every sign-in; identities that have not signed in since then have
none, and linking by address reads only what is recorded (a row never checked is worth nothing).
This fills them, with the very functions a sign-in uses, so the decision sees every identity as
its next sign-in would record it. Idempotent: only rows never checked are touched. Run by the
deployment's one-shot migrate step, after the migrations, as the migration owner.
"""

from __future__ import annotations

import psycopg

from app.hosted.auth.addresses import email_strength, is_private, normalize_email


def backfill_addresses(dsn: str, *, batch: int = 500) -> int:
    """Fill every identity never checked; how many were filled."""
    filled = 0
    with psycopg.connect(dsn) as conn:
        while True:
            rows = conn.execute(
                "SELECT owner_id, id, subject, email, email_verified FROM external_identities"
                " WHERE email_checked_at IS NULL ORDER BY owner_id, id LIMIT %s FOR UPDATE",
                (batch,)).fetchall()
            if not rows:
                break
            for owner_id, identity_id, subject, email, verified in rows:
                normalized = normalize_email(email)
                strength = email_strength(subject, normalized, verified=verified,
                                          private=is_private(email, None))
                conn.execute(
                    "UPDATE external_identities SET email_normalized = %s, email_strength = %s,"
                    " email_checked_at = now() WHERE owner_id = %s AND id = %s",
                    (normalized, strength, owner_id, identity_id))
            filled += len(rows)
            conn.commit()
    return filled
