"""Sanad ASGI entry point. Serve one worker behind a trusted internal HTTPS proxy."""
import asyncio
from contextlib import asynccontextmanager, suppress
from datetime import timedelta
import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from starlette.exceptions import HTTPException

from .common import audit, page
from .database import Store
from .models import Audit, WebSession
from .routes import admin, agent, assets, auth, dashboard, operations, remote, reports, tickets
from .services.consents import expire_due
from .services.printers import poll_all
from .settings import PACKAGE, POLL_SECONDS, REQUEST_LIMIT, Settings, utcnow

log = logging.getLogger('sanad')


async def housekeeping(store):
    next_check = utcnow()
    while True:
        try:
            with store.sessions() as db:
                expire_due(db)
                db.execute(delete(WebSession).where(WebSession.expires_at <= utcnow()))
                db.commit()
            if utcnow() >= next_check:
                next_check = utcnow() + timedelta(seconds=POLL_SECONDS)
                await poll_all(store)
        except Exception as error:
            log.error('Background maintenance failed: %s', type(error).__name__)
        await asyncio.sleep(45)


def build_app(settings: Settings) -> FastAPI:
    store = Store(settings)

    @asynccontextmanager
    async def lifespan(app):
        store.ensure_ready()
        with store.sessions() as db:
            app.state.training = bool(db.scalar(select(Audit.id).where(Audit.action == 'demo.initialized').limit(1)))
        job = asyncio.create_task(housekeeping(store)) if settings.polling else None
        try:
            yield
        finally:
            if job:
                job.cancel()
                with suppress(asyncio.CancelledError):
                    await job
            store.engine.dispose()

    app = FastAPI(title='Sanad LAN', docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan, redirect_slashes=False)
    app.state.store = store
    app.state.settings = settings
    app.state.training = False
    app.mount('/static', StaticFiles(directory=PACKAGE / 'static'), name='static')
    for module in (auth, dashboard, admin, assets, tickets, remote, agent, operations, reports):
        app.include_router(module.router)

    @app.get('/lang/{code}')
    async def language(code: str):
        response = RedirectResponse('/', 303)
        if code in ('ar', 'fr', 'en'):
            response.set_cookie('lang', code, max_age=31536000, httponly=True, samesite='lax', secure=settings.secure)
        return response

    def problem(request, status, message):
        if request.url.path.startswith('/api/'):
            return JSONResponse({'detail': message}, status_code=status)
        request.state.user = None
        return page(request, 'error.html', 'تعذّر تنفيذ الطلب', http_status=status, message=message, status_code=status)

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        if exc.status_code == 303:
            return RedirectResponse(exc.headers['Location'], 303)
        detail = {404: 'تعذّر العثور على الصفحة أو السجل المطلوب.', 405: 'طريقة الطلب غير مسموحة.'}.get(exc.status_code, str(exc.detail))
        response = problem(request, exc.status_code, detail)
        if exc.headers:
            response.headers.update(exc.headers)
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return problem(request, 422, 'بعض الحقول ناقصة أو غير صالحة. راجع البيانات وأعد المحاولة.')

    @app.exception_handler(IntegrityError)
    async def conflict(request, exc):
        return problem(request, 409, 'تعارضت العملية مع سجل قائم. راجع المعرّفات الفريدة والعلاقات ثم حاول من جديد.')

    @app.middleware('http')
    async def protect(request: Request, call_next):
        path = request.url.path
        is_static = path.startswith('/static/')
        raw_length = request.headers.get('content-length', '')
        maximum = 16384 if path == '/api/client/heartbeat' else REQUEST_LIMIT
        if request.headers.get('host', '').lower() != settings.host:
            response = JSONResponse({'detail': 'Invalid host'}, status_code=400)
        elif request.method == 'POST' and (not raw_length.isdecimal() or len(raw_length) > 12 or 'transfer-encoding' in request.headers):
            response = problem(request, 411, 'يلزم إرسال حجم الطلب.')
        elif request.method == 'POST' and int(raw_length) > maximum:
            response = problem(request, 413, 'تجاوز الطلب الحجم المسموح.')
        else:
            try:
                response = await call_next(request)
            except Exception as error:
                log.error('Request processing failed: %s', type(error).__name__)
                response = problem(request, 500, 'حدث خطأ داخلي. راجع سجل الخدمة أو تواصل مع المدير.')
        if not is_static:
            response.headers['Cache-Control'] = 'private, no-store'
        response.headers['Content-Security-Policy'] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; "
            "connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self' rustdesk:"
        )
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        # Same-origin POSTs must retain Origin for the synchronizer-token check.
        response.headers['Referrer-Policy'] = 'same-origin'
        response.headers['Permissions-Policy'] = 'camera=(), microphone=(), geolocation=()'
        if settings.secure:
            response.headers['Strict-Transport-Security'] = 'max-age=31536000'
        denied = response.status_code >= 400 and not is_static
        sensitive = request.method == 'GET' and (path.startswith(('/admin', '/assets/', '/tickets/')) or path == '/reports')
        if denied or sensitive and response.status_code == 200:
            remote_action = path.startswith('/remote/') or path.endswith('/remote')
            action = ('remote.rejected' if remote_action else 'request.rejected') if denied else 'page.viewed'
            try:
                with store.sessions() as db:
                    audit(db, request, action, path, f'{request.method} {response.status_code}')
                    db.commit()
            except Exception as error:
                log.error('Audit write failed: %s', type(error).__name__)
        return response

    return app


app = build_app(Settings.from_env())
