import json
from collections import Counter
from uuid import uuid4

from starlette.requests import Request
from starlette.responses import Response

from . import tools
from .guard import Denied, TOOLS, record

VERSION = '2025-06-18'
HTTP = {'INVALID_TOKEN': 401, 'FORBIDDEN': 403, 'STOPPED': 503, 'UNAVAILABLE': 503,
        'BAD_VERSION': 400, 'BODY_TOO_LARGE': 413, 'RATE_LIMIT': 429, 'METHOD': 405}
RPC = {'INVALID_PARAMS': -32602, 'INVALID_REQUEST': -32600, 'METHOD_NOT_FOUND': -32601, 'PARSE_ERROR': -32700}


def encode(message):
    return json.dumps(message, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()


def unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise Denied('INVALID_REQUEST')
    return data


async def parse(request):
    if request.method != 'POST':
        raise Denied('METHOD')
    if request.headers.get('content-type', '').split(';')[0].strip() != 'application/json':
        raise Denied('INVALID_REQUEST')
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 16384:
            raise Denied('BODY_TOO_LARGE')
        body.extend(chunk)
    try:
        message = json.loads(body.decode('utf-8'), object_pairs_hook=unique)
        encode(message)
    except (ValueError, RecursionError):
        raise Denied('PARSE_ERROR') from None
    if not isinstance(message, dict) or message.get('jsonrpc') != '2.0' or not isinstance(message.get('method'), str):
        raise Denied('INVALID_REQUEST')
    method = message['method']
    if request.headers.get('mcp-protocol-version') != VERSION and method != 'initialize':
        raise Denied('BAD_VERSION')
    if (method == 'notifications/initialized' and 'id' in message or
            method != 'notifications/initialized' and type(message.get('id')) not in (int, str)):
        raise Denied('INVALID_REQUEST')
    return message


class Transport:
    rows_enabled = False

    def __init__(self, app):
        self.guard = app.state.guard
        self.delivery = app.state.delivery
        self.active = Counter()
        self.counts = Counter()
        self.minute = None

    def admit(self, subject, name):
        now = self.guard.clock().replace(second=0, microsecond=0)
        if self.minute != now:
            self.minute = now
            self.counts.clear()
        self.counts[subject.grant_id] += 1
        if self.counts[subject.grant_id] > 60 or self.active[subject.user_id] >= 2:
            raise Denied('RATE_LIMIT')
        if name in TOOLS:
            key = subject.user_id, name
            self.counts[key] += 1
            if self.counts[key] > 30:
                raise Denied('RATE_LIMIT')
        self.active[subject.user_id] += 1

    async def __call__(self, scope, receive, send):
        request = Request(scope, receive)
        headers = request.headers
        trace = uuid4().hex
        response_headers = {'Cache-Control': 'no-store', 'X-Trace-Id': trace, 'MCP-Protocol-Version': VERSION}
        guard = self.guard
        audit = dict(request_id=uuid4().hex)
        envelope = {'jsonrpc': '2.0', 'id': None}
        admitted = None
        started = False

        async def respond(body, status=200):
            nonlocal started
            started = True
            await Response(body, status, headers=response_headers, media_type='application/json')(scope, receive, send)

        async def reject(reason, logged=False):
            if not logged:
                try:
                    async with guard.sessions.begin() as db:
                        await record(db, guard.clock(), 'denied', trace=trace, **audit,
                                     hits=0, charged=0, sent=0, reason=reason)
                except Exception:
                    guard.audit_failed = True
                    reason = 'UNAVAILABLE'
            if reason in HTTP:
                if reason == 'INVALID_TOKEN':
                    response_headers['WWW-Authenticate'] = f'Bearer resource_metadata="{guard.issuer}/.well-known/oauth-protected-resource"'
                await respond(encode(dict(error=reason, trace_id=trace)), HTTP[reason])
            elif reason in RPC:
                await respond(encode(dict(envelope, error=dict(code=RPC[reason], message=reason, data={'trace_id': trace}))))
            else:
                result = dict(isError=True, content=[{'type': 'text', 'text': f'{reason} · 请核对权限和请求条件后重试。{trace}'}])
                await respond(encode(dict(envelope, result=result)))

        try:
            if (scope['scheme'] != 'https' or len(headers.getlist('host')) != 1
                    or headers['host'] not in ('portal.test', 'portal.test:443') or len(headers.getlist('origin')) > 1
                    or headers.get('origin', guard.issuer) != guard.issuer or 'x-app-switch-session' in headers
                    or request.query_params):
                raise Denied('FORBIDDEN')
            scheme, _, token = headers.get('authorization', '').partition(' ')
            if scheme.lower() != 'bearer' or len(headers.getlist('authorization')) != 1:
                raise Denied('INVALID_TOKEN')
            async with guard.sessions.begin() as db:
                subject = await guard.inspect(db, token, audit=audit)
            message = await parse(request)
            envelope['id'] = message.get('id')
            method, params = message['method'], message.get('params', {})
            if message.keys()-{'jsonrpc', 'id', 'method', 'params'} or not isinstance(params, dict):
                raise Denied('INVALID_PARAMS')
            name = params.get('name') if method == 'tools/call' else None
            self.admit(subject, name)
            admitted = subject.user_id
            if method == 'tools/call':
                args = params.get('arguments', {})
                if name not in TOOLS or params.keys()-{'name', 'arguments'} or not isinstance(args, dict):
                    raise Denied('INVALID_PARAMS')
                mode = args.get('mode', 'view')
                if mode not in ('view', 'bulk'):
                    raise Denied('INVALID_PARAMS')
                fields, filters = args.get('fields', []), args.get('filters', [])
                audit.update(trace_id=trace, grain='employee' if self.rows_enabled else 'probe', fields=[], filters=[])
                if isinstance(fields, list):
                    audit['fields'] = [f for f in tools.FIELD['enum'] if f in fields]
                if isinstance(filters, list):
                    audit['filters'] = [dict(field=f['field'], op=f['op']) for f in filters[:3] if isinstance(f, dict)
                                        and f.get('field') in tools.FIELD['enum'] and f.get('op') in ('eq', 'lt', 'gte')]
                body = None

                async def query(subject):
                    nonlocal body
                    result, hits = await tools.execute(guard, subject, name, args, audit, rows_enabled=self.rows_enabled,
                                                       delivery=self.delivery)
                    body = encode(dict(envelope, result=result))
                    if len(body) > 65536:
                        raise Denied('RESPONSE_TOO_LARGE')
                    return hits

                async def dispatch(trace_id):
                    await respond(body)

                result = await self.delivery.deliver(token, name, query, dispatch, mode=mode, audit=audit,
                                                     cursor=args.get('cursor'))
                if not started:
                    await reject('UNAVAILABLE' if result.status == 'unknown' else result.status, logged=True)
                return
            if method == 'initialize':
                if (set(params) != {'protocolVersion', 'capabilities', 'clientInfo'}
                        or not isinstance(params['protocolVersion'], str) or not isinstance(params['capabilities'], dict)
                        or not isinstance(params['clientInfo'], dict)
                        or not all(isinstance(params['clientInfo'].get(k), str) for k in ('name', 'version'))):
                    raise Denied('INVALID_PARAMS')
                result = dict(protocolVersion=VERSION, capabilities={'tools': {}}, serverInfo={'name': 'synthetic-hr', 'version': '1'})
            elif method in ('ping', 'notifications/initialized', 'tools/list'):
                if params:
                    raise Denied('INVALID_PARAMS')
                result = {'tools': tools.describe(await guard.tools(token), self.delivery.bulk_limit is not None)} if method == 'tools/list' else {}
            else:
                raise Denied('METHOD_NOT_FOUND')
            async with guard.sessions.begin() as db:
                if await guard.inspect(db, token) != subject:
                    raise Denied('REQUERY_REQUIRED')
                await record(db, guard.clock(), 'protocol', trace=trace, **audit, method=method)
            if method == 'notifications/initialized':
                await respond(b'', 202)
            else:
                await respond(encode(dict(envelope, result=result)))
        except Denied as error:
            await reject(str(error))
        except Exception:
            if started:
                raise
            await reject('UNAVAILABLE')
        finally:
            if admitted is not None:
                self.active[admitted] -= 1


def install(app):
    app.state.mcp = Transport(app)
    app.add_route('/mcp', app.state.mcp)
