local redis = require 'resty.redis'

local plugin = { VERSION = '1.0.0', PRIORITY = 900 }

-- Redis runs the refill, deduction and save together so concurrent requests
-- cannot consume the same token. Redis TIME gives all gateways the same clock.
local bucket_script = [[
local clock = redis.call('TIME')
local now = tonumber(clock[1]) + tonumber(clock[2]) / 1000000
local capacity = tonumber(ARGV[1])
local refill = tonumber(ARGV[2])
local saved = redis.call('HMGET', KEYS[1], 'tokens', 'updated')
local tokens = tonumber(saved[1]) or capacity
local updated = tonumber(saved[2]) or now
tokens = math.min(capacity, tokens + math.max(0, now - updated) * refill)
local allowed = 0
local retry = 0
if tokens >= 1 then
  tokens = tokens - 1
  allowed = 1
else
  retry = math.ceil((1 - tokens) / refill)
end
redis.call('HSET', KEYS[1], 'tokens', tostring(tokens), 'updated', tostring(now))
redis.call('EXPIRE', KEYS[1], math.ceil(capacity / refill) + 60)
return {allowed, retry}
]]

local function rule(config, path, method)
  if method == 'POST' and (path == '/agent-api/auth/login' or path:find('^/agent%-api/auth/signup/')) then
    return 'login', config.login_capacity, config.login_rate
  end
  if method == 'POST' and path:find('/turns$') then
    return 'agent', config.agent_capacity, config.agent_rate
  end
  if method == 'POST' and path:find('/submissions$') then
    return 'submission', config.submission_capacity, config.submission_rate
  end
  return 'default', config.default_capacity, config.default_rate
end

function plugin:access(config)
  local name, capacity, refill = rule(config, kong.request.get_path(), kong.request.get_method())
  local key = 'mindloom:rate:v1:' .. name .. ':' .. kong.client.get_forwarded_ip()
  local client = redis:new()
  client:set_timeout(config.timeout_ms)
  local connected = client:connect(config.redis_host, config.redis_port)
  if not connected then
    kong.log.err('Rate-limit Redis is unavailable')
    return kong.response.exit(503, { message = 'Rate limiting is temporarily unavailable.' })
  end

  local result, err = client:eval(bucket_script, 1, key, capacity, refill)
  if not result then
    kong.log.err('Rate-limit check failed: ', err)
    client:close()
    return kong.response.exit(503, { message = 'Rate limiting is temporarily unavailable.' })
  end
  client:set_keepalive(10000, 50)
  if result[1] == 0 then 
    return kong.response.exit(429, { message = 'Too many requests. Please try again later.' },
      { ['Retry-After'] = tostring(result[2]) })
  end
end

return plugin
