import asyncio
import logging
from dataclasses import dataclass
from time import monotonic
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError

from .guard import Denied, TOOLS, digest, record
from .models import Cursor, Grant, Usage


@dataclass(frozen=True)
class Result:
    status: str
    trace_id: str


class Delivery:
    def __init__(self, guard, limit, *, bulk_limit=None):
        self.guard = guard
        self.limit = limit
        self.bulk_limit = bulk_limit

    def ceiling(self, subject):
        if type(self.limit) is not int or self.limit != 3:
            raise Denied('UNAVAILABLE')
        if self.bulk_limit is None:
            return self.limit
        if type(self.bulk_limit) is not int or self.bulk_limit != 5:
            raise Denied('UNAVAILABLE')
        return self.bulk_limit if subject.policy[0] is True else self.limit

    async def charge(self, db, subject, hits):
        limit = self.ceiling(subject)
        user_id = subject.user_id
        if not hits:
            return
        window = self.guard.clock().astimezone(ZoneInfo('Asia/Shanghai')).replace(minute=0, second=0, microsecond=0)
        await db.execute(insert(Usage).values(user_id=user_id, window_start=window).on_conflict_do_nothing())
        usage = await db.scalar(select(Usage).where(Usage.user_id == user_id, Usage.window_start == window)
                                .with_for_update())
        if not usage:
            raise Denied('UNAVAILABLE')
        if usage.used + hits > limit:
            raise Denied('QUOTA_EXCEEDED')
        usage.used += hits

    async def deliver(self, token, tool, query, send, *, mode='view', switched=False, audit=None, cursor=None):
        guard = self.guard
        trace = uuid4().hex if audit is None else audit['trace_id']
        start = monotonic()
        hits = 0
        subject = None
        ready = asyncio.Event()
        committed = False
        meta = dict(request_id=uuid4().hex, tool=tool if tool in TOOLS else None,
                    object_ref='synthetic.roster', batch='S1', page=1, grain='probe', fields=[], filters=[])

        if audit is not None:
            meta.update({key: audit[key] for key in ('request_id', 'grain', 'fields', 'filters')})

        async def event(db, stage, reason=None):
            elapsed = int((monotonic() - start) * 1000)
            await record(db, guard.clock(), stage, trace=trace, latency=elapsed,
                         **meta, reason=reason, hits=hits, charged=hits if stage == 'prepared' else 0,
                         sent=hits if stage == 'sent' else 0 if stage == 'denied' else None)

        def fault():
            guard.audit_failed = True
            logging.getLogger(__name__).error('MCP delivery unavailable trace=%s', trace)

        async def finish(stage, reason=None):
            try:
                async with guard.sessions.begin() as db:
                    await event(db, stage, reason)
            except Exception:
                fault()
                return Result('UNAVAILABLE' if stage == 'denied' else 'unknown', trace)
            return Result(reason or stage, trace)

        async def dispatch():
            await ready.wait()
            await send(trace)

        try:
            async with guard.sessions.begin() as db:
                subject = await guard.inspect(db, token, tool, switched=switched, audit=meta)
                if tool not in TOOLS:
                    raise Denied('NOT_AVAILABLE')
                if mode == 'bulk' and subject.policy[0] is not True:
                    raise Denied('EXPORT_REQUIRED')
                if mode != 'view' and not (mode == 'bulk' and tool == TOOLS[-1] and self.bulk_limit is not None):
                    raise Denied('UNSUPPORTED')
                self.ceiling(subject)
                if tool == TOOLS[-1] and isinstance(cursor, str):
                    meta['page'] = await db.scalar(select(Cursor.next_page).where(
                        Cursor.digest == digest(cursor), Cursor.user_id == subject.user_id,
                        Cursor.grant_id == subject.grant_id, Cursor.expires_at > guard.clock()))
                await event(db, 'request')
            async with asyncio.timeout(5):
                count = await query(subject)
            if type(count) is not int or not 0 <= count <= 2 or (tool != TOOLS[-1] and count):
                raise Denied('UNAVAILABLE')
            hits = count
            async with guard.sessions.begin() as db:
                if await guard.inspect(db, token, tool, switched=switched) != subject:
                    raise Denied('REQUERY_REQUIRED')
                await self.charge(db, subject, hits)
                await db.execute(update(Grant).where(Grant.id == subject.grant_id).values(last_used_at=guard.clock()))
                await event(db, 'prepared')
                guard.inflight[trace] = asyncio.create_task(dispatch())
            committed = True
        except Denied as error:
            return await finish('denied', str(error))
        except TimeoutError:
            return await finish('denied', 'TIMEOUT')
        except Exception as error:
            if isinstance(error, SQLAlchemyError):
                fault()
            return await finish('denied', 'UNAVAILABLE')
        finally:
            if not committed and trace in guard.inflight:
                guard.inflight.pop(trace).cancel()
        ready.set()
        try:
            await guard.inflight[trace]
        except asyncio.CancelledError:
            result = await finish('unknown')
            if asyncio.current_task().cancelling():
                raise
            return result
        except Exception:
            return await finish('unknown')
        finally:
            guard.inflight.pop(trace, None)
        return await finish('sent')
