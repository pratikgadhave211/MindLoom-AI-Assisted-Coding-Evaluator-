local http = require 'resty.http'

-- Run after the request-rate limiter so repeated invalid requests are limited.
local plugin = { VERSION = '1.0.0', PRIORITY = 800 }

-- These routes must be reachable before the user has signed in.
local public_routes = {
  ['POST /agent-api/auth/login'] = true,
  ['POST /agent-api/auth/signup/start'] = true,
  ['POST /agent-api/auth/signup/verify'] = true,
  ['POST /agent-api/auth/signup/complete'] = true,
  ['POST /agent-api/auth/refresh'] = true,
  ['POST /agent-api/auth/logout'] = true,
  ['GET /agent-api/auth/google/login'] = true,
  ['GET /agent-api/auth/google/callback'] = true,
}

function plugin:access(config)
  local method = kong.request.get_method()
  local path = kong.request.get_path()
  if method == 'OPTIONS' or public_routes[method .. ' ' .. path] then
    return
  end

  local cookie = kong.request.get_header('cookie')
  if not cookie then
    return kong.response.exit(401, { message = 'Please sign in.' })
  end

  -- FastAPI remains the source of truth for JWTs and revoked sessions.
  local client = http.new()
  client:set_timeout(config.timeout_ms)
  local headers = { Cookie = cookie }
  local check_method = 'GET'
  local check_url = config.auth_url .. '/auth/me'
  local upgrade = kong.request.get_header('upgrade')
  if upgrade and upgrade:lower() == 'websocket' then
    -- The existing refresh endpoint checks the live session and request origin.
    -- Its access-cookie response is intentionally not sent to the browser.
    check_method = 'POST'
    check_url = config.auth_url .. '/auth/refresh'
    headers.Origin = kong.request.get_header('origin')
  end
  local response = client:request_uri(check_url, { method = check_method, headers = headers })
  if not response or response.status >= 500 then
    kong.log.err('Session verification service is unavailable')
    return kong.response.exit(503, { message = 'Authentication is temporarily unavailable.' })
  end
  if response.status == 401 or response.status == 403 then
    return kong.response.exit(response.status, { message = 'Please sign in.' })
  end
  if response.status ~= 200 then
    return kong.response.exit(503, { message = 'Authentication is temporarily unavailable.' })
  end
end

return plugin
