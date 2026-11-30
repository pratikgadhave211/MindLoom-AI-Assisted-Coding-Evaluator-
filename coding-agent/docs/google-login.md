# Google login: code guide

MindLoom uses Google OpenID Connect to identify a user and a separate MindLoom
session plus a short-lived access JWT to recognize that user afterward. Google credentials and session tokens
must stay private. Do not paste the client secret into chat or commit `.env`.

## Files

- `src/coding_agent/auth/settings.py` reads the local settings.
- `src/coding_agent/auth/google.py` starts login, creates state, nonce and PKCE,
  exchanges Google's authorization code and validates Google's identity token.
- `src/coding_agent/auth/sessions.py` creates a user and a session, stores a
  hash of the session token, reads sessions and checks workspace ownership.
- `src/coding_agent/auth/routes.py` provides login, callback, current user and
  logout endpoints. Cookies are HTTP-only and use SameSite=Lax.
- `src/coding_agent/middleware/auth.py` requires a valid access JWT and session
  for HTTP routes by default. Only the explicitly listed login, signup, refresh,
  callback and logout routes bypass this check; they apply their own checks.
- `src/coding_agent/api.py` checks workspace ownership for attempt routes and
  validates terminal WebSocket sessions separately. State-changing protected
  HTTP requests check the browser's Origin against `FRONTEND_ORIGIN`.
- `src/coding_agent/attempts.py` and `memory.py` record the user who creates an
  attempt. Chat IDs continue to be the LangGraph checkpoint thread IDs.
- `src/coding_agent/database/migrations/002_auth_sessions.sql` adds session and
  one-time login state tables. Existing unassigned workspaces stay unassigned.

## Local configuration

In Google Cloud, create a Web application OAuth client. Register this exact
redirect URI if using the defaults:

```
http://localhost:8000/auth/google/callback
```

Add these values to `coding-agent/.env`:

```
GOOGLE_CLIENT_ID=your-client-id
GOOGLE_CLIENT_SECRET=your-client-secret
GOOGLE_REDIRECT_URI=http://localhost:8000/auth/google/callback
FRONTEND_ORIGIN=http://localhost:5174
SESSION_COOKIE_SECURE=false
```

Use `localhost` consistently for the frontend and callback; `127.0.0.1` and
`localhost` do not share cookies. Set `SESSION_COOKIE_SECURE=true` when serving
the app over HTTPS. Run `python -m coding_agent.database.migrate` to apply the
schema, start the API and Vite on the configured ports, and visit `/app`.

## Troubleshooting

- **Google sign-in is not configured:** set the client ID, secret and database URL.
- **redirect_uri_mismatch:** the callback in `.env` must exactly match the URI
  registered in Google Cloud, including port, hostname and path.
- **Login expired / invalid state:** start a fresh login in the same browser;
  the login state lasts ten minutes and is used once.
- **Sign-in succeeds but the page is signed out:** check that frontend and
  callback use the same hostname and that secure cookies are not enabled on
  plain local HTTP.
- **403 Invalid request origin:** ensure `FRONTEND_ORIGIN` exactly matches the
  browser's origin, including the port.
- **Attempt not found:** the attempt may belong to another account or be an
  older workspace with no assigned owner. Do not assign it automatically.
- **PostgreSQL unavailable:** start the existing database and verify
  `CHECKPOINT_DATABASE_URL`; never reset the volume to fix a connection issue.

Google login needs a live test with actual OAuth credentials. Open terminals
recheck the session and workspace ownership every five seconds. After expiry,
revocation, or a database error, the terminal disconnects and its workspace is
restarted to stop terminal processes. Revocation is therefore not instantaneous.
