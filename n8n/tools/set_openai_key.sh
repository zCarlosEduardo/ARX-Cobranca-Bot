#!/usr/bin/env bash
# Grava a chave da OpenAI nas credenciais do n8n (API GPT Jorge e API Jorge).
# Uso: 1) coloque OPENAI_API_KEY=... no .env   2) bash n8n/tools/set_openai_key.sh
set -euo pipefail
cd "$(dirname "$0")/../.."
export MSYS_NO_PATHCONV=1
KEY="$(grep -E '^OPENAI_API_KEY=' .env | head -1 | cut -d= -f2-)"
[ -n "$KEY" ] || { echo "Falta OPENAI_API_KEY no .env"; exit 1; }
python -I -c "
import json,sys
k=sys.argv[1]
json.dump([{'id':'4WeEKAxENGqEtUmv','name':'API GPT Jorge','type':'httpBearerAuth','data':{'token':k}},
           {'id':'Ol4Q9tiDZgTldzW6','name':'API Jorge','type':'openAiApi','data':{'apiKey':k}}],open('.openai-creds.json','w'))" "$KEY"
docker cp .openai-creds.json cobranca-bot-n8n-1:/tmp/openai-creds.json
docker exec cobranca-bot-n8n-1 n8n import:credentials --input=/tmp/openai-creds.json | tail -1
docker exec -u root cobranca-bot-n8n-1 rm -f /tmp/openai-creds.json
rm -f .openai-creds.json
echo "Reinicie o n8n para aplicar: docker compose --env-file .env -f infra/compose.dev.yml restart n8n"
