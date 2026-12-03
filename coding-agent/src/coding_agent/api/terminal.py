import asyncio
import secrets

from fastapi import WebSocket, WebSocketDisconnect

from .terminal_io import receive_input, send_output


def register(app, token):
    from . import SESSION_CHECK_INTERVAL, Terminal, auth_settings, current_user, owns_attempt

    @app.websocket('/attempts/{attempt_id}/terminal')
    async def terminal_connection(websocket: WebSocket, attempt_id: str):
        allowed = {auth_settings()['frontend']} if token is None else {
            'http://localhost:5173', 'http://127.0.0.1:5173',
            'http://localhost:5174', 'http://127.0.0.1:5174',
        }
        if websocket.headers.get('origin') not in allowed:
            await websocket.close(code=1008)
            return
        await websocket.accept()
        terminal = None
        reserved = False
        output_task = None
        config = None
        try:
            if token is not None:
                auth = await asyncio.wait_for(websocket.receive_json(), timeout=5)
                supplied = auth.get('token', '') if isinstance(auth, dict) else ''
                if not isinstance(supplied, str) or not secrets.compare_digest(supplied, token):
                    await websocket.close(code=1008)
                    return
            else:
                config = auth_settings()
                user = await asyncio.to_thread(current_user, config['database_url'], websocket.cookies.get('mindloom_session'))
                if not user or not await asyncio.to_thread(owns_attempt, config['database_url'], user['id'], attempt_id):
                    await websocket.close(code=1008)
                    return
            try:
                container = app.state.manager.terminal_workspace(attempt_id)
                reserved = True
                terminal = await asyncio.to_thread(Terminal, container)
            except (KeyError, ValueError):
                await websocket.send_json({'type': 'error', 'message': 'Workspace unavailable or terminal already open.'})
                return
            except Exception:
                await websocket.send_json({'type': 'error', 'message': 'Could not start the workspace terminal.'})
                return

            await websocket.send_json({'type': 'ready'})
            output_task = asyncio.create_task(send_output(websocket, terminal))
            await receive_input(websocket, terminal, attempt_id, token, config,
                                current_user, owns_attempt, SESSION_CHECK_INTERVAL)
        except (WebSocketDisconnect, asyncio.TimeoutError, ValueError, OSError):
            pass
        finally:
            if reserved:
                try:
                    await asyncio.to_thread(app.state.manager.release_terminal, attempt_id)
                except Exception:
                    print('Could not restart the workspace after closing its terminal.')
            if terminal:
                try:
                    await asyncio.to_thread(terminal.close)
                except Exception:
                    print('Could not cleanly close the workspace terminal.')
            if output_task:
                output_task.cancel()
                await asyncio.gather(output_task, return_exceptions=True)
            try:
                await websocket.close()
            except Exception:
                pass
