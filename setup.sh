#!/bin/sh
set -eu
cd "$(dirname "$0")"
umask 077
case "${1:-}" in
  ""|--agent|--service) ;;
  *) echo "Использование: ./setup.sh [--agent|--service]" >&2; exit 2 ;;
esac
if [ ! -e .env ]; then
  password=$(openssl rand -hex 18)
  (set -C; sed "s/^ADMIN_PASSWORD=.*/ADMIN_PASSWORD=$password/" .env.example > .env)
  printf 'Пароль Hub (сохранён в .env)  %s\n' "$password"
fi
mkdir -p reports
mkdir -p .agent/run
chmod 700 .agent
chmod 755 .agent/run
chmod 755 reports
docker compose up -d --build
echo "Bazaltix Hub · http://127.0.0.1:$(sed -n 's/^HUB_PORT=//p' .env | head -1)/"
if [ "${1:-}" = "--agent" ]; then
  exec python3 bridge.py
elif [ "${1:-}" = "--service" ]; then
  exec python3 service.py install
fi
