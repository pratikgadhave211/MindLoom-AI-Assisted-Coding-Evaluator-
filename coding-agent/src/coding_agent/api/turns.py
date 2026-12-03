from uuid import UUID
from fastapi import HTTPException
from .models import Prompt


def register(app, token):
    from . import check_prompt
    @app.post('/attempts/{attempt_id}/chats/{chat_id}/turns', status_code=202)
    def start_chat_turn(attempt_id: str, chat_id: str, request: Prompt):
        try:
            prompt = check_prompt(request.prompt)
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from None
        request_id = None
        if request.request_id is not None:
            try:
                request_id = str(UUID(request.request_id))
            except (ValueError, AttributeError):
                raise HTTPException(status_code=400, detail='Invalid request ID.') from None
        try:
            if request_id:
                turn_id, status = app.state.manager.start_turn(attempt_id, prompt, chat_id=chat_id, request_id=request_id)
            else:
                turn_id = app.state.manager.start_turn(attempt_id, prompt, chat_id=chat_id)
                status = 'running'
            return {'turn_id': turn_id, 'status': status}
        except KeyError:
            raise HTTPException(status_code=404, detail='Chat not found.') from None
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from None
        except RuntimeError:
            raise HTTPException(status_code=503, detail="Privacy scan unavailable. The prompt was not sent.") from None

    @app.post("/attempts/{attempt_id}/turns", status_code=202)
    def start_turn(attempt_id: str, request: Prompt):
        try:
            prompt = check_prompt(request.prompt)
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from None
        try:
            turn_id = app.state.manager.start_turn(attempt_id, prompt)
            return {"turn_id": turn_id, "status": "running"}
        except KeyError:
            raise HTTPException(status_code=404, detail="Attempt not found.") from None
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from None
        except RuntimeError:
            raise HTTPException(status_code=503, detail="Privacy scan unavailable. The prompt was not sent.") from None
