from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from .schemas import EmailInput, OTPInput, PasswordInput, LoginInput
from . import routes

router = APIRouter()


@router.post('/signup/start')
def signup_start(request: Request, data: EmailInput):
    config = routes.settings()
    routes.check_origin(request, config)
    try:
        request_id = routes.start_signup(config, data.email, request.client.host)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    except Exception:
        raise HTTPException(status_code=503, detail='Could not send the verification email.') from None
    return {'request_id': request_id, 'message': 'Verification code sent.'}


@router.post('/signup/verify')
def signup_verify(request: Request, data: OTPInput):
    config = routes.settings()
    routes.check_origin(request, config)
    try:
        verification = routes.verify_signup(config, data.request_id, data.otp, request.client.host)
    except ValueError as error:
        raise HTTPException(status_code=429, detail=str(error)) from None
    if not verification:
        raise HTTPException(status_code=400, detail='Incorrect or expired code.')
    response = JSONResponse({'message': 'Email verified.'})
    response.set_cookie('mindloom_signup', verification, httponly=True, secure=config['secure_cookie'], samesite='lax', max_age=600)
    return response


@router.post('/signup/complete')
def signup_complete(request: Request, data: PasswordInput):
    config = routes.settings()
    routes.check_origin(request, config)
    if data.password != data.confirm_password:
        raise HTTPException(status_code=400, detail='Passwords do not match.')
    try:
        token = routes.complete_signup(config, request.cookies.get('mindloom_signup'), data.password)
        response = routes.signed_in(JSONResponse({'message': 'Account created.'}), token, config)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    response.delete_cookie('mindloom_signup')
    return response


@router.post('/login')
def email_login(request: Request, data: LoginInput):
    config = routes.settings()
    routes.check_origin(request, config)
    try:
        token = routes.password_login(config, data.email, data.password, request.client.host)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    if not token:
        raise HTTPException(status_code=401, detail='Invalid email or password.')
    return routes.signed_in(JSONResponse({'message': 'Signed in.'}), token, config)
