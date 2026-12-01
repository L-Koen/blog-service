# --force-recreate: code is volume-mounted, so plain `up -d` sees no change
# and keeps the old container (and its stale in-memory code) running.
MYUID="$(id -u)" MYGID="$(id -g)" docker compose --env-file .env up --build -d --force-recreate
