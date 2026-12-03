import json
from fastapi import HTTPException, Request
from fastapi.responses import StreamingResponse


def register(app, token):
    @app.get("/attempts/{attempt_id}/turns/{turn_id}/events")
    def turn_events(attempt_id: str, turn_id: str, request: Request):
        return stream_events(attempt_id, turn_id, request)

    @app.get('/attempts/{attempt_id}/chats/{chat_id}/turns/{turn_id}/events')
    def chat_turn_events(attempt_id: str, chat_id: str, turn_id: str, request: Request):
        return stream_events(attempt_id, turn_id, request, chat_id)

    def stream_events(attempt_id, turn_id, request, chat_id=None):
        def read_events(after, timeout):
            if chat_id is None:
                return app.state.manager.events(attempt_id, turn_id, after, timeout=timeout)
            return app.state.manager.events(attempt_id, turn_id, after, timeout=timeout, chat_id=chat_id)
        try:
            after = int(request.headers.get("last-event-id", "0"))
            if after < 0:
                raise ValueError()
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid event ID.") from None
        try:
            read_events(after, timeout=0)
        except KeyError:
            raise HTTPException(status_code=404, detail="Turn not found.") from None
        except ValueError:
            raise HTTPException(status_code=410, detail="Earlier events are no longer available.") from None

        def stream():
            cursor = after
            while True:
                try:
                    events, done = read_events(cursor, timeout=1)
                except (KeyError, ValueError):
                    yield 'event: error\ndata: {"type":"error","message":"Event history is unavailable."}\n\n'
                    return
                for event in events:
                    cursor = event["id"]
                    yield f"id: {cursor}\nevent: {event['type']}\ndata: {json.dumps(event)}\n\n"
                if done:
                    return
                if not events:
                    yield ": keepalive\n\n"
        return StreamingResponse(stream(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})
