import test from 'node:test';
import assert from 'node:assert/strict';
import { sessionFetch } from './sessionFetch.js';

test('refreshes an expired access token and retries once', async () => {
  const calls = [];
  const send = async (url) => {
    calls.push(url);
    if (calls.length === 1) return { status: 401, ok: false };
    return { status: 200, ok: true };
  };
  const result = await sessionFetch('/agent-api/challenges', {}, send);
  assert.equal(result.status, 200);
  assert.deepEqual(calls, ['/agent-api/challenges', '/agent-api/auth/refresh', '/agent-api/challenges']);
});

test('does not retry a request if its session was revoked', async () => {
  const calls = [];
  const send = async (url) => { calls.push(url); return { status: 401, ok: false }; };
  const result = await sessionFetch('/agent-api/challenges', {}, send);
  assert.equal(result.status, 401);
  assert.equal(calls.length, 2);
});
