import secrets
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from . import routes

router = APIRouter()


@router.get('/google/login')
def login():
    config = routes.settings()
    try:
        state, url = routes.begin_login(config)
    except ValueError as error:
        raise HTTPException(status_code=503, detail=str(error)) from None
    response = RedirectResponse(url)
    response.set_cookie('mindloom_login', state, httponly=True, secure=config['secure_cookie'], samesite='lax', max_age=600)
    return response


@router.get('/google/callback')
def callback(request: Request, state: str = '', code: str = ''):
    config = routes.settings()
    cookie = request.cookies.get('mindloom_login', '')
    if not state or not code or not cookie or not secrets.compare_digest(state, cookie):
        raise HTTPException(status_code=400, detail='Login could not be verified. Please try again.')
    try:
        identity = routes.finish_login(config, state, code)
        token = routes.create_session(config['database_url'], identity)
    except Exception:
        raise HTTPException(status_code=400, detail='Google sign-in failed. Please try again.') from None
    response = RedirectResponse(config['frontend'] + '/app', status_code=303)
    response.delete_cookie('mindloom_login')
    return routes.signed_in(response, token, config)
