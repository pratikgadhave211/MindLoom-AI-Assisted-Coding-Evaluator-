from fastapi import HTTPException
from .models import ApprovalDecision


def register(app, token):
    @app.get('/attempts/{attempt_id}/chats')
    def list_chats(attempt_id: str):
        try:
            return app.state.manager.list_chats(attempt_id)
        except KeyError:
            raise HTTPException(status_code=404, detail='Attempt not found.') from None
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from None

    @app.post('/attempts/{attempt_id}/chats', status_code=201)
    def create_chat(attempt_id: str):
        try:
            return app.state.manager.create_chat(attempt_id)
        except KeyError:
            raise HTTPException(status_code=404, detail='Attempt not found.') from None
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from None

    @app.post('/attempts/{attempt_id}/chats/{chat_id}/turns/{turn_id}/approval')
    def decide_approval(attempt_id: str, chat_id: str, turn_id: str, decision: ApprovalDecision):
        try:
            app.state.manager.decide_approval(attempt_id, chat_id, turn_id, decision.call_id, decision.approval_id, decision.approved)
            return {"status": "accepted"}
        except KeyError:
            raise HTTPException(status_code=404, detail="Attempt not found.") from None
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from None

    @app.get('/attempts/{attempt_id}/chats/{chat_id}/history')
    def chat_history(attempt_id: str, chat_id: str):
        try:
            return app.state.manager.chat_history(attempt_id, chat_id)
        except KeyError:
            raise HTTPException(status_code=404, detail='Chat not found.') from None
