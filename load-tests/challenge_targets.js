import http from 'k6/http';
import { check, fail, sleep } from 'k6';
import { Counter, Trend } from 'k6/metrics';

const listTime = new Trend('challenge_list_success_ms', true);
const detailTime = new Trend('challenge_detail_success_ms', true);
const listErrors = new Counter('challenge_list_errors');
const detailErrors = new Counter('challenge_detail_errors');
const listSuccess = new Counter('challenge_list_success_count');
const detailSuccess = new Counter('challenge_detail_success_count');
const headers = { Cookie: `mindloom_session=${__ENV.TEST_SESSION}; mindloom_access=${__ENV.TEST_ACCESS}` };
const listUrl = `${__ENV.BASE_URL}/agent-api/challenges`;
const detailUrl = `${listUrl}/flaskr-secure-search`;

export const options = {
  vus: 5,
  duration: '30s',
  thresholds: {
    challenge_list_success_ms: ['p(95)<500'],
    challenge_detail_success_ms: ['p(95)<500'],
    http_req_failed: ['rate<0.01'],
    checks: ['rate>0.99'],
  },
};

export function setup() {
  // Warm both cache entries before collecting the measured samples.
  if (http.get(listUrl, { headers }).status !== 200 || http.get(detailUrl, { headers }).status !== 200) {
    fail('Could not warm the challenge cache.');
  }
}

export default function () {
  const list = http.get(listUrl, { headers, timeout: '10s', tags: { name: 'challenge-list' } });
  const listOk = check(list, { 'challenge list returned 200': (result) => result.status === 200 });
  if (listOk) { listTime.add(list.timings.duration); listSuccess.add(1); }
  else listErrors.add(1, { status: String(list.status) });

  const detail = http.get(detailUrl, { headers, timeout: '10s', tags: { name: 'challenge-detail' } });
  const detailOk = check(detail, { 'challenge detail returned 200': (result) => result.status === 200 });
  if (detailOk) { detailTime.add(detail.timings.duration); detailSuccess.add(1); }
  else detailErrors.add(1, { status: String(detail.status) });
  sleep(2);
}
