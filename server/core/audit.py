from sqlalchemy import Connection, text


def append_audit(tx: Connection, event: dict) -> None:
    """Write Audit + orgId on the caller's transaction. Never commit or swallow errors."""
    if not tx.in_transaction():
        raise RuntimeError("audit requires an active transaction")
    tx.execute(
        text("""INSERT INTO report_audit_logs
        (org_id,report_id,version,actor_id,action,before_status,after_status,
         reason,recorded_at,request_id,body_hash)
        VALUES (:orgId,:reportId,:version,:actorId,:action,:beforeStatus,
                :afterStatus,:reason,:recordedAt,:requestId,:bodyHash)"""),
        event,
    )
