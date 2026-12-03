from fastapi import HTTPException, Request
from .models import AttemptRequest


def register(app, token):
    @app.post("/attempts", status_code=201)
    def create_attempt(http_request: Request, request: AttemptRequest | None = None):
        try:
            if token is not None:
                attempt_id = app.state.manager.create(request.challenge_id) if request and request.challenge_id else app.state.manager.create()
            else:
                challenge = request.challenge_id if request and request.challenge_id else 'flaskr-secure-search'
                attempt_id = app.state.manager.create(challenge, user_id=http_request.state.user['id'])
            return {"attempt_id": attempt_id, "status": "ready"}
        except ValueError:
            raise HTTPException(status_code=400, detail="Challenge unavailable.") from None
        except Exception:
            raise HTTPException(status_code=503, detail="Could not start an isolated workspace. Check Docker and PostgreSQL.") from None

    @app.get('/attempts/{attempt_id}/question')
    def question(attempt_id: str):
        try:
            return app.state.manager.question(attempt_id)
        except KeyError:
            raise HTTPException(status_code=404, detail='Attempt not found.') from None

    @app.post("/attempts/{attempt_id}/resume")
    def resume_attempt(attempt_id: str):
        try:
            return {"attempt_id": app.state.manager.resume(attempt_id), "status": "ready"}
        except KeyError:
            raise HTTPException(status_code=404, detail="Attempt not found.") from None
        except ValueError:
            raise HTTPException(status_code=409, detail="Attempt is already open or unavailable.") from None
        except Exception:
            raise HTTPException(status_code=503, detail="Could not reopen the workspace.") from None

    @app.get("/attempts/{attempt_id}/history")
    def history(attempt_id: str):
        try:
            return app.state.manager.history(attempt_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="Attempt not found.") from None

    @app.get('/attempts/{attempt_id}/predictometer')
    def predictometer(attempt_id: str):
        try:
            return app.state.manager.predictometer(attempt_id)
        except KeyError:
            raise HTTPException(status_code=404, detail='Attempt not found.') from None
        except Exception:
            raise HTTPException(status_code=503, detail='Evaluation is temporarily unavailable.') from None

    @app.delete("/attempts/{attempt_id}")
    def close_attempt(attempt_id: str):
        try:
            volume = app.state.manager.close(attempt_id)
            return {"status": "closed", "workspace_volume": volume}
        except KeyError:
            raise HTTPException(status_code=404, detail="Attempt not found.") from None
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from None
        except Exception:
            raise HTTPException(status_code=503, detail="Could not stop the workspace.") from None
