local typedefs = require 'kong.db.schema.typedefs'

return {
  name = 'session-auth',
  fields = {
    { consumer = typedefs.no_consumer },
    { protocols = typedefs.protocols_http },
    { config = { type = 'record', fields = {
      { auth_url = { type = 'string', required = true } },
      { timeout_ms = { type = 'integer', default = 3000, gt = 0 } },
    } } },
  },
}
