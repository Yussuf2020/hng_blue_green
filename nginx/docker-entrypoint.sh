#!/bin/sh
set -e

envsubst '$ACTIVE_POOL $BLUE_UPSTREAM_HOST $GREEN_UPSTREAM_HOST $UPSTREAM_PORT' \
  < /app/nginx.conf.template > /etc/nginx/nginx.conf

nginx -g 'daemon off;'
