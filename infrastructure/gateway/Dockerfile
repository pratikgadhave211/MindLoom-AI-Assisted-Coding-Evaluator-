FROM kong:3.9

USER root
COPY plugins/token-bucket /usr/local/share/lua/5.1/kong/plugins/token-bucket
COPY plugins/session-auth /usr/local/share/lua/5.1/kong/plugins/session-auth
USER kong
