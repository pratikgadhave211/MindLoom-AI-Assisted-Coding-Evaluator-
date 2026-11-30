// Retry once with a new access token while the three-day session remains valid.
export async function sessionFetch(url, options = {}, send = fetch) {
  let response = await send(url, { ...options, credentials: 'same-origin' });
  if (response.status === 401) {
    const refreshed = await send('/agent-api/auth/refresh', { method: 'POST', credentials: 'same-origin' });
    if (refreshed.ok) response = await send(url, { ...options, credentials: 'same-origin' });
  }
  return response;
}
