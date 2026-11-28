#!/bin/bash

# Avvia Nginx
nginx

# Avvia il tunnel SSH inverso
# La porta 8080 della VM Oracle viene forwardata alla porta 80 locale
autossh -M 0 -N \
    -o "ServerAliveInterval=30" \
    -o "ServerAliveCountMax=3" \
    -o "ExitOnForwardFailure=yes" \
    -R 8080:localhost:80 \
    ubuntu@robotready.duckdns.org &

# Mantieni il container vivo
tail -f /dev/null
