"""Compare submitted files using a disposable, isolated Docker helper."""
import json
import re
import subprocess
from uuid import uuid4

from ..container_workspace import IMAGE, docker


COMPARE = r'''
import difflib, hashlib, json, sys
from pathlib import Path

name = sys.argv[1]
start = int(sys.argv[2])

def read(root):
    root = Path(root)
    current = root
    for part in Path(name).parts:
        current = current / part
        if current.is_symlink():
            return {'status': 'unavailable', 'reason': 'Symbolic links are not supported.'}
    if not current.exists():
        return {'status': 'missing'}
    if not current.is_file() or current.stat().st_size > 256 * 1024:
        return {'status': 'unavailable', 'reason': 'File is not a small text file.'}
    try:
        data = current.read_bytes()
        if b'\x00' in data:
            raise ValueError('binary')
        lines = data.decode('utf-8').splitlines()
    except (UnicodeError, ValueError, OSError):
        return {'status': 'unavailable', 'reason': 'File is not readable UTF-8 text.'}
    excerpt = '\n'.join(lines[start - 1:start + 99])
    return {'status': 'available', 'text': excerpt[:6000], 'start_line': start,
            'sha256': hashlib.sha256(data).hexdigest(),
            'next_line': start + 100 if len(lines) >= start + 100 else None,
            'truncated': len(excerpt) > 6000}

before = read('/initial')
after = read('/submitted')
if 'unavailable' in (before['status'], after['status']):
    status = 'unavailable'
elif before['status'] == after['status'] == 'missing':
    status = 'missing'
elif before['status'] == 'missing':
    status = 'added'
elif after['status'] == 'missing':
    status = 'deleted'
else:
    status = 'unchanged' if before['sha256'] == after['sha256'] else 'modified'
diff = list(difflib.unified_diff(before.get('text', '').splitlines(), after.get('text', '').splitlines(),
                                 fromfile='initial/' + name, tofile='submitted/' + name, lineterm=''))
diff_text = '\n'.join(diff)
print(json.dumps({'status': status, 'path': name, 'initial': before, 'submitted': after,
                  'diff_excerpt': diff_text[:12000], 'diff_truncated': len(diff_text) > 12000,
                  'evidence_ids': ['initial-file:' + name, 'submitted-file:' + name],
                  'note': 'Diff covers the returned excerpts only.'}))
'''

LIST_FILES = r'''
import json, os, sys
from pathlib import Path
root = Path('/submitted')
files = []
cursor = int(sys.argv[1])
seen = 0
long_paths_skipped = False
skip = {'.git', '.ssh', '.aws', 'node_modules', '.venv', '.agent-deps', '__pycache__', '.pytest_cache'}
for folder, directories, names in os.walk(root, followlinks=False):
    directories[:] = sorted(name for name in directories if name.lower() not in skip and name.lower() != '.env'
                            and not name.lower().startswith('.env.') and not (Path(folder) / name).is_symlink())
    for name in sorted(names):
        path = Path(folder) / name
        if path.is_symlink() or name.lower() == '.env' or name.lower().startswith('.env.') or name.lower().endswith(('.pem', '.key', '.p12', '.pfx')):
            continue
        relative = path.relative_to(root).as_posix()
        if len(relative) > 512:
            long_paths_skipped = True
            continue
        if seen >= cursor:
            files.append(relative)
        seen += 1
        if len(files) > 25:
            break
    if len(files) > 25:
        break
print(json.dumps({'status': 'available', 'paths': files[:25], 'long_paths_skipped': long_paths_skipped,
                  'next_cursor': cursor + 25 if len(files) > 25 else None}))
'''


def list_snapshot_files(snapshot, cursor=0):
    """List a bounded page of files from a submitted snapshot."""
    if type(cursor) is not int or cursor < 0:
        raise ValueError('Invalid file cursor.')
    if not isinstance(snapshot, str) or not re.fullmatch(r'coding-agent-submission-[0-9a-f]{32}', snapshot):
        raise ValueError('Invalid snapshot reference.')
    try:
        docker('volume', 'inspect', snapshot)
    except (OSError, subprocess.SubprocessError):
        return {'status': 'unavailable', 'reason': 'The workspace snapshot is unavailable.'}
    name = 'coding-agent-evidence-' + uuid4().hex
    try:
        result = subprocess.run(['docker', 'run', '--rm', '--name', name, '--network', 'none', '--read-only',
            '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges', '--memory', '256m', '--cpus', '1',
            '--pids-limit', '64', '--mount', f'type=volume,source={snapshot},target=/submitted,readonly',
            '--entrypoint', 'python', IMAGE, '-c', LIST_FILES, str(cursor)], capture_output=True, text=True,
            encoding='utf-8', timeout=30, check=True)
        return json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return {'status': 'unavailable', 'reason': 'Workspace listing failed.'}
    finally:
        try:
            docker('rm', '-f', name)
        except (OSError, subprocess.SubprocessError):
            pass


def compare_snapshots(initial, submitted, path, start_line):
    """Mount only the two named volumes, read-only and without network access."""
    from .evidence_reader import safe_path
    path = safe_path(path)
    for name in (initial, submitted):
        if not isinstance(name, str) or not re.fullmatch(r'coding-agent-submission-[0-9a-f]{32}', name):
            raise ValueError('Invalid snapshot reference.')
        try:
            docker('volume', 'inspect', name)
        except (OSError, subprocess.SubprocessError):
            return {'status': 'unavailable', 'reason': 'A workspace snapshot is unavailable.'}
    name = 'coding-agent-evidence-' + uuid4().hex
    try:
        result = subprocess.run(['docker', 'run', '--rm', '--name', name, '--network', 'none', '--read-only',
            '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges', '--memory', '256m', '--cpus', '1',
            '--pids-limit', '64', '--mount', f'type=volume,source={initial},target=/initial,readonly',
            '--mount', f'type=volume,source={submitted},target=/submitted,readonly',
            '--entrypoint', 'python', IMAGE, '-c', COMPARE, path, str(start_line)],
            capture_output=True, text=True, encoding='utf-8', timeout=30, check=True)
        return json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return {'status': 'unavailable', 'reason': 'Workspace comparison failed.'}
    finally:
        try:
            docker('rm', '-f', name)
        except (OSError, subprocess.SubprocessError):
            pass
