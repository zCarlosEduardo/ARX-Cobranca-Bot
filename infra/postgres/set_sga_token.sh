#!/usr/bin/env bash
# Grava o token do SGA (Hinova) de uma empresa, cifrado com SGA_CHAVE_MESTRA.
# Cada empresa tem o seu SGA e o seu token. Para a empresa "minha-assoc", coloque no .env (local, fora do git):
#   SGA_TOKEN_MINHA_ASSOC=...   (slug em maiusculas, "-" vira "_")
# e rode: bash infra/postgres/set_sga_token.sh minha-assoc
# Para "ancore" tambem vale SGA_TOKEN (compatibilidade).
set -euo pipefail
cd "$(dirname "$0")/../.."
SLUG="${1:-ancore}"
get() { grep -E "^$1=" .env | head -1 | cut -d= -f2- || true; }
VAR="SGA_TOKEN_$(echo "$SLUG" | tr 'a-z-' 'A-Z_')"
TOKEN="$(get "$VAR")"; [ -n "$TOKEN" ] || TOKEN="$(get SGA_TOKEN)"; KEY="$(get SGA_CHAVE_MESTRA)"
[ -n "$TOKEN" ] || { echo "Falta $VAR (ou SGA_TOKEN) no .env"; exit 1; }
[ -n "$KEY" ] || { echo "Falta SGA_CHAVE_MESTRA no .env"; exit 1; }
docker exec -i cobranca-bot-postgres-1 psql -v ON_ERROR_STOP=1 -q -U postgres -d cobranca -v slug="$SLUG" -v tok="$TOKEN" -v key="$KEY" <<'SQL'
INSERT INTO company_sga (company_id, token_encrypted)
SELECT id, pgp_sym_encrypt(:'tok', :'key') FROM companies WHERE slug = :'slug'
ON CONFLICT (company_id) DO UPDATE SET token_encrypted = EXCLUDED.token_encrypted, updated_at = now();
SELECT 'token gravado para ' || :'slug' AS resultado;
SQL
