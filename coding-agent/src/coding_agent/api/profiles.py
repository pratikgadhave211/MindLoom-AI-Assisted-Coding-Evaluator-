from fastapi import HTTPException, Query, Request


def register(app, token):
    from . import auth_settings, profile
    @app.get('/profile')
    def user_profile(request: Request):
        return profile.get_profile(auth_settings()['database_url'], request.state.user)

    @app.get('/profile/submissions')
    def profile_submissions(request: Request, limit: int = Query(20, ge=1, le=50), offset: int = Query(0, ge=0)):
        return {'submissions': profile.get_submissions(auth_settings()['database_url'], request.state.user['id'], limit, offset)}

    @app.get('/profile/reports/{submission_id}')
    def profile_report(submission_id: str, request: Request):
        result = profile.get_report(auth_settings()['database_url'], request.state.user['id'], submission_id)
        if not result:
            raise HTTPException(status_code=404, detail='Report not found.')
        return result
