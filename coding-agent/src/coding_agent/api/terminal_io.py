import asyncio
import codecs


async def send_output(websocket, terminal):
    decoder = codecs.getincrementaldecoder('utf-8')(errors='replace')
    try:
        while True:
            data = await asyncio.to_thread(terminal.read)
            if not data:
                break
            await websocket.send_json({'type': 'output', 'data': decoder.decode(data)})
    except Exception:
        pass
    try:
        await websocket.close()
    except Exception:
        pass


async def receive_input(websocket, terminal, attempt_id, token, config, current_user, owns_attempt, interval):
    next_check = asyncio.get_running_loop().time() + interval
    while True:
        if token is None:
            remaining = max(0, next_check - asyncio.get_running_loop().time())
            try:
                message = await asyncio.wait_for(websocket.receive_json(), timeout=remaining)
            except asyncio.TimeoutError:
                message = None
            if asyncio.get_running_loop().time() >= next_check:
                try:
                    active = await asyncio.to_thread(current_user, config['database_url'], websocket.cookies.get('mindloom_session'))
                    permitted = active and await asyncio.to_thread(owns_attempt, config['database_url'], active['id'], attempt_id)
                except Exception:
                    permitted = False
                if not permitted:
                    await websocket.close(code=1008, reason='Session expired or access revoked.')
                    break
                next_check = asyncio.get_running_loop().time() + interval
            if message is None:
                continue
        else:
            message = await websocket.receive_json()
        if message.get('type') == 'input' and isinstance(message.get('data'), str) and len(message['data']) <= 16384:
            await asyncio.to_thread(terminal.write, message['data'])
        elif message.get('type') == 'resize':
            cols, rows = message.get('cols'), message.get('rows')
            if type(cols) is int and type(rows) is int and 1 <= cols <= 500 and 1 <= rows <= 200:
                await asyncio.to_thread(terminal.resize, cols, rows)
        elif message.get('type') == 'close':
            break
