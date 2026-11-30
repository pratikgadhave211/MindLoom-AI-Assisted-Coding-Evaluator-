# Email login and signup

The signup flow sends a six-digit code, verifies the code, then lets the user
set and confirm their password. `SMTP_*`, `OTP_HMAC_SECRET`, and `JWT_SECRET_KEY`
are read from `.env`; never commit or log them. The secrets must stay stable
across server restarts and must match across backend instances.

`auth/password.py` sends email through Python's SMTP library, stores an HMAC of
the code, limits attempts, and hashes passwords with Argon2id. OTPs expire in
ten minutes, permit five wrong attempts and can be used only once. Successful
verification creates a separate, short-lived proof in an HTTP-only cookie.

`auth/routes.py` provides signup start, code verification, signup completion,
login and refresh endpoints. State-changing requests require the configured
frontend origin. An email already associated with Google is not automatically
merged into an email/password account.

The access JWT expires after 15 minutes. The HTTP-only session cookie is the
refresh credential, backed by a hashed session in PostgreSQL and valid for three
days. The frontend retries a request once after refreshing the access JWT. A
refresh does not extend or rotate the original three-day session; logout removes
the database session. The terminal uses the same server-side session and checks
it while connected.

Local SMTP settings: `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`
and `SMTP_FROM`. For Gmail, use an App Password rather than the account's normal
password. If delivery fails, verify those values and the account's SMTP access.
The app cannot guarantee an accepted email was delivered to an inbox.

The rate limits currently use the IP seen by FastAPI. If a reverse proxy is
added, configure trusted proxy handling before using them for real users.
