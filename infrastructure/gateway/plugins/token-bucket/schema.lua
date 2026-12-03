local typedefs = require 'kong.db.schema.typedefs'

return {
  name = 'token-bucket',
  fields = {
    { consumer = typedefs.no_consumer },
    { protocols = typedefs.protocols_http },
    { config = { type = 'record', fields = {
      { redis_host = { type = 'string', required = true } },
      { redis_port = { type = 'integer', default = 6379, between = { 1, 65535 } } },
      { timeout_ms = { type = 'integer', default = 500, gt = 0 } },
      { login_capacity = { type = 'integer', default = 10, gt = 0 } },
      { login_rate = { type = 'number', default = 0.2, gt = 0 } },
      { agent_capacity = { type = 'integer', default = 20, gt = 0 } },
      { agent_rate = { type = 'number', default = 0.5, gt = 0 } },
      { submission_capacity = { type = 'integer', default = 10, gt = 0 } },
      { submission_rate = { type = 'number', default = 0.2, gt = 0 } },
      { default_capacity = { type = 'integer', default = 120, gt = 0 } },
      { default_rate = { type = 'number', default = 2, gt = 0 } },
    } } },
  },
}
