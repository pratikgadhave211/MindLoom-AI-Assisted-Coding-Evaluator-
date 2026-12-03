import http from 'k6/http';
import { check, fail } from 'k6';
import { Counter, Trend } from 'k6/metrics';

const arrivals = Number(__ENV.USERS);
const headers = { Cookie: `mindloom_session=${__ENV.TEST_SESSION}; mindloom_access=${__ENV.TEST_ACCESS}` };
const url = `${__ENV.BASE_URL}/agent-api/challenges`;
const successTime = new Trend('successful_challenge_ms', true);
const status200 = new Counter('status_200');
const status429 = new Counter('status_429');
const status503 = new Counter('status_503');
const statusOther = new Counter('status_other');

export const options = {
  scenarios: {
    challenge_arrivals: {
      executor: 'constant-arrival-rate',
      rate: arrivals,
      timeUnit: '1m',
      duration: '1m',
      preAllocatedVUs: 100,
      maxVUs: 500,
      gracefulStop: '10s',
    },
  },
  thresholds: {
    // Stop early for heavy failures; a passing run still requires under 1%.
    http_req_failed: ['rate<0.01', { threshold: 'rate<0.10', abortOnFail: true, delayAbortEval: '10s' }],
    successful_challenge_ms: ['p(95)<500'],
    dropped_iterations: ['count==0'],
  },
};

export function setup() {
  if (http.get(url, { headers, timeout: '10s' }).status !== 200) fail('Cache warm-up failed.');
}

export default function () {
  const response = http.get(url, { headers, timeout: '10s', tags: { name: 'challenge-list' } });
  if (check(response, { 'challenge list returned 200': (value) => value.status === 200 })) {
    status200.add(1);
    successTime.add(response.timings.duration);
  } else if (response.status === 429) status429.add(1);
  else if (response.status === 503) status503.add(1);
  else statusOther.add(1, { status: String(response.status) });
}
