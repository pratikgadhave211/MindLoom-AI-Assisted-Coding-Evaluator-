"""FastAPI setup and public entry point: coding_agent.api:app."""

import asyncio
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from redis import Redis
from redis.backoff import NoBackoff
from redis.retry import Retry
from starlette.requests import HTTPConnection

from .. import profile
from ..attempts import AttemptManager
from ..auth.routes import router as auth_router
from ..auth.sessions import current_user, owns_attempt
from ..auth.settings import settings as auth_settings
from ..auth.tokens import valid_access
from ..cache.redis_cache import CacheBusy, ChallengeCache
from ..config import load_config
from ..database.challenges import list_challenges
from ..middleware.auth import make_auth_middleware
from ..runtime.sanity import check_prompt
from ..terminal import Terminal
from .models import ApprovalDecision, AttemptRequest, FileSave, Prompt, SubmissionRequest

SESSION_CHECK_INTERVAL = 5


def create_app(manager=None, token=None, cache=None):
    @asynccontextmanager
    async def lifespan(app):
        yield
        if hasattr(app.state.manager, 'shutdown'):
            await asyncio.to_thread(app.state.manager.shutdown)
        if app.state.challenge_cache:
            app.state.challenge_cache.close()

    app = FastAPI(title='Coding Agent API', lifespan=lifespan)
    app.state.manager = manager or AttemptManager()
    if cache is None and token is None:
        cache = ChallengeCache(Redis.from_url(load_config().redis_url, socket_timeout=0.2,
                                               socket_connect_timeout=0.2, decode_responses=True,
                                               retry=Retry(NoBackoff(), 0)))
    app.state.challenge_cache = cache
    app.middleware('http')(make_auth_middleware(
        lambda: auth_settings(), lambda *args: valid_access(*args),
        lambda *args: current_user(*args), test_token=token,
    ))
    app.add_middleware(CORSMiddleware, allow_origins=[auth_settings()['frontend']], allow_credentials=True,
                       allow_methods=['GET', 'POST', 'PUT', 'DELETE'],
                       allow_headers=['Authorization', 'Content-Type', 'Last-Event-ID'])

    def authorize(request: HTTPConnection):
        # HTTP routes use this shared ownership check; WebSockets check separately.
        if token is not None or request.scope['type'] == 'websocket':
            return
        attempt_id = request.path_params.get('attempt_id')
        if attempt_id and not owns_attempt(auth_settings()['database_url'], request.state.user['id'], attempt_id):
            raise HTTPException(status_code=404, detail='Attempt not found.')

    app.router.dependencies.append(Depends(authorize))
    app.include_router(auth_router)

    from . import attempts, challenges, chats, events, files, profiles, submissions, terminal, turns

    for routes in (challenges, profiles, terminal, attempts, submissions, chats, turns, events, files):
        routes.register(app, token)
    return app


app = create_app()
