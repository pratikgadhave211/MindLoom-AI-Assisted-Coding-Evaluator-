from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse, JSONResponse
from . import routes

router = APIRouter()


@router.post('/refresh')
def refresh(request: Request):
    config = routes.settings()
    routes.check_origin(request, config)
    token = request.cookies.get('mindloom_session')
    if not routes.current_user(config['database_url'], token):
        raise HTTPException(status_code=401, detail='Please sign in.')
    response = JSONResponse({'message': 'Session refreshed.'})
    response.set_cookie('mindloom_access', routes.issue_access(token, config['jwt_secret']), httponly=True, secure=config['secure_cookie'], samesite='lax', max_age=900)
    return response


@router.get('/me')
def me(request: Request):
    config = routes.settings()
    token = request.cookies.get('mindloom_session')
    if not routes.valid_access(request.cookies.get('mindloom_access'), token, config['jwt_secret']):
        raise HTTPException(status_code=401, detail='Please sign in.')
    user = routes.current_user(config['database_url'], token)
    if not user:
        raise HTTPException(status_code=401, detail='Please sign in.')
    return user


@router.post('/logout')
def logout(request: Request):
    config = routes.settings()
    if request.headers.get('origin') != config['frontend']:
        raise HTTPException(status_code=403, detail='Invalid request origin.')
    token = request.cookies.get('mindloom_session')
    if not routes.current_user(config['database_url'], token):
        raise HTTPException(status_code=401, detail='Please sign in.')
    routes.revoke_session(config['database_url'], token)
    response = RedirectResponse(config['frontend'], status_code=303)
    response.delete_cookie('mindloom_session')
    response.delete_cookie('mindloom_access')
    return response
