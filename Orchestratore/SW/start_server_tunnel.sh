autossh -M 0 -N \
    -o "ServerAliveInterval=30" \
    -o "ServerAliveCountMax=3" \
    -o "ExitOnForwardFailure=yes" \
    -i ssh-key-2026-10-25.key \
    -R 8080:localhost:80 \
    ubuntu@robotready.duckdns.org
