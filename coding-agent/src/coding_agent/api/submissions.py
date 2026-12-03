from uuid import UUID
from fastapi import HTTPException
from .models import SubmissionRequest


def register(app, token):
    @app.post('/attempts/{attempt_id}/submissions', status_code=202)
    def submit(attempt_id: str, request: SubmissionRequest):
        try:
            request_id = str(UUID(request.request_id))
        except (ValueError, AttributeError):
            raise HTTPException(status_code=400, detail='Invalid request ID.') from None
        try:
            return app.state.manager.submit(attempt_id, request_id)
        except KeyError:
            raise HTTPException(status_code=404, detail='Attempt not found.') from None
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from None
        except Exception:
            raise HTTPException(status_code=503, detail='Could not prepare submission.') from None

    @app.get('/attempts/{attempt_id}/submissions/{submission_id}')
    def submission(attempt_id: str, submission_id: str):
        try:
            return app.state.manager.submission(attempt_id, submission_id)
        except KeyError:
            raise HTTPException(status_code=404, detail='Submission not found.') from None
