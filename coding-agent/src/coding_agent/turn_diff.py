"""Capture workspace text and reuse the submission diff comparison."""
import difflib
import json

from .container_workspace import run_in_container
from .evaluation.submission_evidence import COMPARE_PROGRAM

exec(COMPARE_PROGRAM)

CAPTURE = '''
import json, os
from pathlib import Path
root = Path('/workspace/challenge')
files = {}
total = 0
for folder, directories, names in os.walk(root, followlinks=False):
    directories[:] = [name for name in directories if name not in {'.git', '.venv', '.agent-deps', 'node_modules', '__pycache__', '.pytest_cache', 'instance'} and not (Path(folder) / name).is_symlink()]
    for name in names:
        path = Path(folder) / name
        if name.lower() == '.env' or name.lower().startswith('.env.') or name.lower().endswith(('.pem', '.key', '.p12', '.pfx')) or path.is_symlink():
            continue
        try:
            if path.stat().st_size > 256 * 1024:
                raise ValueError('Workspace file exceeds turn diff limits')
            text = path.read_text(encoding='utf-8')
            total += len(text.encode('utf-8'))
            if total > 1024 * 1024 or len(files) >= 2000:
                raise ValueError('Workspace exceeds turn diff limits')
            files[path.relative_to(root).as_posix()] = text
        except (OSError, UnicodeError):
            continue
print(json.dumps(files, ensure_ascii=False))
'''


def capture_workspace(workspace):
    result = run_in_container(workspace, ['python', '-c', CAPTURE], output_limit=3 * 1024 * 1024)
    if result['exit_code'] != 0 or result['truncated'] or result['timed_out']:
        raise ValueError('Could not capture workspace changes.')
    return json.loads(result['output'])
