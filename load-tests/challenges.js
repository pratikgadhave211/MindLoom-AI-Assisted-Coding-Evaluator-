import http from 'k6/http';
import { check, sleep } from 'k6';
import { Counter } from 'k6/metrics';

const users = Number(__ENV.USERS || 5);
const smoke = __ENV.SMOKE === '1';
const status200 = new Counter('status_200');
const status401 = new Counter('status_401');
const status429 = new Counter('status_429');
const status503 = new Counter('status_503');
const statusOther = new Counter('status_other');

export const options = {
  scenarios: {
    challenge_reads: {
      executor: 'ramping-vus',
      stages: smoke
        ? [{ duration: '5s', target: users }, { duration: '5s', target: users }, { duration: '2s', target: 0 }]
        : [{ duration: '20s', target: users }, { duration: '15s', target: users }, { duration: '5s', target: 0 }],
      gracefulRampDown: '5s',
    },
  },
  thresholds: {
    // Stop a batch if the environment is already struggling.
    http_req_failed: [{ threshold: 'rate<0.10', abortOnFail: true, delayAbortEval: '10s' }],
    checks: ['rate>0.90'],
  },
};

export default function () {
  const response = http.get(`${__ENV.BASE_URL}/agent-api/challenges`, {
    headers: { Cookie: `mindloom_session=${__ENV.TEST_SESSION}; mindloom_access=${__ENV.TEST_ACCESS}` },
    timeout: '10s',
    tags: { name: 'challenge-list' },
  });
  check(response, { 'challenge list returned 200': (result) => result.status === 200 });
  if (response.status === 200) status200.add(1);
  else if (response.status === 401) status401.add(1);
  else if (response.status === 429) status429.add(1);
  else if (response.status === 503) status503.add(1);
  else statusOther.add(1, { status: String(response.status) });
  sleep(5);
}
