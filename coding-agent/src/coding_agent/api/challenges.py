from pathlib import Path
from fastapi import HTTPException


def register(app, token):
    from . import CacheBusy, list_challenges, load_config
    def cached_challenge(key, loader):
        if app.state.challenge_cache is None:
            return loader()
        try:
            return app.state.challenge_cache.get_or_load(key, loader)
        except CacheBusy as error:
            raise HTTPException(status_code=503, detail=str(error)) from error

    @app.get('/challenges')
    def challenges():
        return cached_challenge('challenges', lambda: {
            'challenges': list_challenges(load_config().checkpoint_database_url)
        })

    @app.get('/challenges/{challenge_id}')
    def challenge_details(challenge_id: str):
        def load_challenge():
            challenge = next((item for item in list_challenges(load_config().checkpoint_database_url)
                              if item['id'] == challenge_id), None)
            if not challenge:
                raise HTTPException(status_code=404, detail='Challenge not found.')
            path = Path(__file__).resolve().parents[3] / 'challenges' / challenge_id / 'question.md'
            if not path.is_file() or path.resolve().parent.parent != (Path(__file__).resolve().parents[3] / 'challenges').resolve():
                raise HTTPException(status_code=404, detail='Challenge not found.')
            return {**challenge, 'question': path.read_text(encoding='utf-8')}
        return cached_challenge('challenge:' + challenge_id, load_challenge)
