"""Run isolated, read-only challenge load tests against the local stack."""

import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'coding-agent' / 'src'))
from coding_agent.auth.sessions import create_session, revoke_session
from coding_agent.auth.settings import settings
from coding_agent.auth.tokens import issue_access
from coding_agent.database.connection import connect

OUTPUT = ROOT / '.runtime' / 'load-tests'
OUTPUT.mkdir(parents=True, exist_ok=True)
run_id = uuid.uuid4().hex[:12]
redis_name = 'mindloom-load-redis-' + run_id
gateway_name = 'mindloom-load-gateway-' + run_id
subject = 'mindloom-load-test-' + run_id
config_path = OUTPUT / ('kong-' + run_id + '.yml')
containers = []
session = None
config = settings()
target_mode = '--targets' in sys.argv
arrival_mode = '--arrivals' in sys.argv


def docker(*args, env=None, capture=False, timeout=90):
    return subprocess.run(['docker', *args], check=True, text=True, env=env,
                          capture_output=capture, timeout=timeout)


def run_batch(users, smoke=False):
    label = 'challenge-targets' if target_mode else ('smoke' if smoke else ('arrivals-' + str(users) if arrival_mode else str(users)))
    result_path = OUTPUT / ('result-' + run_id + '-' + label + '.json')
    log_path = OUTPUT / ('k6-' + run_id + '-' + label + '.txt')
    env = os.environ.copy()
    env.update({'TEST_SESSION': session, 'TEST_ACCESS': issue_access(session, config['jwt_secret']),
                'BASE_URL': 'http://' + gateway_name + ':8000', 'USERS': str(users),
                'SMOKE': '1' if smoke else '0'})
    test_name = 'mindloom-load-k6-' + run_id + '-' + label
    containers.append(test_name)
    command = ['docker', 'run', '--rm', '--name', test_name, '--network', 'coding-agent_default', '--cpus', '2',
               '--memory', '1g', '--pids-limit', '512',
               '--env', 'TEST_SESSION', '--env', 'TEST_ACCESS', '--env', 'BASE_URL',
               '--env', 'USERS', '--env', 'SMOKE',
               '--mount', 'type=bind,source=' + str(ROOT / 'load-tests') + ',target=/scripts,readonly',
               '--mount', 'type=bind,source=' + str(OUTPUT) + ',target=/out',
               'grafana/k6:latest', 'run', '--summary-export', '/out/' + result_path.name,
               '/scripts/challenge_targets.js' if target_mode else ('/scripts/arrivals.js' if arrival_mode and not smoke else '/scripts/challenges.js')]
    print('Running ' + label + ' batch...', flush=True)
    with log_path.open('w', encoding='utf-8') as log:
        result = subprocess.run(command, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=120)
    if not result_path.exists():
        print('No k6 summary was produced; see ' + str(log_path), flush=True)
        return False
    summary = json.loads(result_path.read_text(encoding='utf-8'))
    metrics = summary['metrics']
    def values(name):
        metric = metrics.get(name, {})
        return metric.get('values', metric)
    output = {
        'batch': label, 'exit_code': result.returncode,
        'requests': values('http_reqs'), 'failed': values('http_req_failed'),
        'duration_ms': values('http_req_duration'), 'active_users': values('vus'),
        'checks': values('checks'),
        'status_200': values('status_200'), 'status_401': values('status_401'),
        'status_429': values('status_429'), 'status_503': values('status_503'),
        'status_other': values('status_other'),
        'challenge_list_success_ms': values('challenge_list_success_ms'),
        'challenge_detail_success_ms': values('challenge_detail_success_ms'),
        'challenge_list_success_count': values('challenge_list_success_count'),
        'challenge_detail_success_count': values('challenge_detail_success_count'),
        'challenge_list_errors': values('challenge_list_errors'),
        'challenge_detail_errors': values('challenge_detail_errors'),
        'successful_challenge_ms': values('successful_challenge_ms'),
        'dropped_iterations': values('dropped_iterations'), 'iterations': values('iterations'),
    }
    print(json.dumps(output), flush=True)
    return result.returncode == 0


try:
    config_path.write_text(f'''_format_version: '3.0'
services:
  - name: api
    url: http://host.docker.internal:18002
    read_timeout: 360000
    routes:
      - name: api
        paths: [ /agent-api ]
        strip_path: true
    plugins:
      - name: session-auth
        config:
          auth_url: http://host.docker.internal:18002
      - name: token-bucket
        config:
          redis_host: {redis_name}
          default_capacity: 1000000
          default_rate: 10000
''', encoding='utf-8')
    docker('run', '-d', '--name', redis_name, '--network', 'coding-agent_default',
           'redis:7-alpine', 'redis-server', '--maxmemory', '128mb', '--maxmemory-policy', 'noeviction',
           '--save', '', '--appendonly', 'no', capture=True)
    containers.append(redis_name)
    docker('run', '-d', '--name', gateway_name, '--network', 'coding-agent_default',
           '--mount', 'type=bind,source=' + str(config_path) + ',target=/etc/kong/kong.yml,readonly',
           '--env', 'KONG_DATABASE=off', '--env', 'KONG_DECLARATIVE_CONFIG=/etc/kong/kong.yml',
           '--env', 'KONG_PLUGINS=bundled,token-bucket,session-auth', '--env', 'KONG_ADMIN_LISTEN=off',
           '--env', 'KONG_PROXY_LISTEN=0.0.0.0:8000', '--env', 'KONG_NGINX_WORKER_PROCESSES=2',
           '--env', 'KONG_PROXY_ACCESS_LOG=off', 'coding-agent-gateway:latest', capture=True)
    containers.append(gateway_name)
    session = create_session(config['database_url'], {'sub': subject, 'email': subject + '@example.invalid'})
    # Wait for Kong startup, then use a tiny test before any high-load batch.
    for _ in range(45):
        result = subprocess.run(['docker', 'exec', gateway_name, 'kong', 'health'], capture_output=True)
        if result.returncode == 0:
            break
        time.sleep(1)
    else:
        raise RuntimeError('Test gateway did not become healthy.')
    batches = (5,) if target_mode else (5, 1000, 5000) if arrival_mode else (5, 1000, 5000, 10000)
    for users in batches:
        if not run_batch(users, smoke=users == 5):
            print('Stopping: this batch did not meet the safety threshold.', flush=True)
            break
finally:
    try:
        if session:
            revoke_session(config['database_url'], session)
            with connect(config['database_url']) as db:
                db.execute('DELETE FROM users WHERE google_subject = %s', (subject,))
    finally:
        for container in reversed(containers):
            subprocess.run(['docker', 'rm', '-f', container], capture_output=True)
        config_path.unlink(missing_ok=True)
