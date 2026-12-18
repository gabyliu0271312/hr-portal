import json
import secrets
from datetime import timedelta

from sqlalchemy import tuple_

from .guard import Denied, digest
from .models import Cursor


async def page(db, subject, args, now, stmt, model, snapshot, rows_enabled):
    conditions = sorted((f['field'], f['op'], f['value']) for f in args.get('filters', []))
    query = (args['fields'], conditions, args.get('mode', 'view'), snapshot['order'])
    export, scopes = subject.policy
    permissions = (subject.version, export, [tuple(scope) for scope in scopes])
    binding = dict(user_id=subject.user_id, grant_id=subject.grant_id, object_ref=args['object_ref'],
                   query_digest=digest(json.dumps(query)), permission_digest=digest(json.dumps(permissions)),
                   batch=snapshot['snapshot_id'])
    limit = 2
    if 'cursor' in args:
        current = await db.get(Cursor, digest(args['cursor']))
        if (not current or current.expires_at <= now
                or any(getattr(current, k) != v for k, v in binding.items())):
            raise Denied('REQUERY_REQUIRED')
        limit = current.page_limit
        stmt = stmt.where(tuple_(model.synced_at, model.id) < (current.last_sync, current.last_key))
    size = args.get('page_size', limit)
    if size > limit:
        raise Denied('INVALID_PARAMS')
    if rows_enabled is not True:
        return [], size, None
    records = (await db.execute(stmt.limit(size + 1))).mappings().all()
    if len(records) <= size:
        return records, size, None
    last = records[size-1]
    cursor = secrets.token_urlsafe(32)
    db.add(Cursor(digest=digest(cursor), **binding, expires_at=now + timedelta(minutes=5),
                  last_key=last['id'], last_sync=last['synced_at'], page_limit=size,
                  next_page=current.next_page + 1 if 'cursor' in args else 2))
    return records[:size], size, cursor
