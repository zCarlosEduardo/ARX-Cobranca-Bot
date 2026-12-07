#!/bin/sh
# Backup diário do Postgres (bot, n8n e Evolution) em /backups/AAAA-MM-DD/<banco>.dump (pg_dump -Fc).
# Roda uma vez por dia na hora BACKUP_HOUR (horário de Brasília) e, se BACKUP_ON_START=true, logo ao subir
# quando ainda não há backup do dia. Guarda BACKUP_KEEP_DAYS dias. Ao terminar grava o resultado no banco do bot
# (record_backup), que o fluxo 20 confere: backup com falha ou atrasado > 26 h vira alerta no grupo de alertas.
# Restaurar: pg_restore -h <host> -U <user> -d <banco> --clean --if-exists /backups/<dia>/<banco>.dump
set -u
: "${BACKUP_HOUR:=3}" "${BACKUP_KEEP_DAYS:=14}" "${BACKUP_ON_START:=true}"
DBS="${BOT_DB} ${N8N_DB} ${EVOLUTION_DB}"

registrar() {  # $1 = true|false, $2 = detalhe
  # (psql -c não interpola :'var'; pelo stdin interpola e escapa o texto)
  echo "SELECT record_backup(:'ok'::boolean, :'det');" \
    | psql -d "$BOT_DB" -v ON_ERROR_STOP=1 -qAt -v ok="$1" -v det="$2" >/dev/null 2>&1 \
    || echo "[backup] não consegui registrar o resultado no banco"
}

fazer_backup() {
  dia=$(date +%F); dir="/backups/$dia"; tmp="$dir.tmp"
  rm -rf "$tmp"; mkdir -p "$tmp"
  falhou=""; resumo=""
  for db in $DBS; do
    if pg_dump -Fc -d "$db" -f "$tmp/$db.dump" 2>"$tmp/$db.err"; then
      tam=$(du -h "$tmp/$db.dump" | cut -f1); resumo="$resumo $db=$tam"; rm -f "$tmp/$db.err"
    else
      falhou="$falhou $db($(head -c 200 "$tmp/$db.err" | tr '\n' ' '))"
    fi
  done
  if [ -z "$falhou" ]; then
    rm -rf "$dir"; mv "$tmp" "$dir"
    echo "[backup] ok $dia:$resumo"; registrar true "ok $dia:$resumo"
  else
    echo "[backup] FALHOU $dia:$falhou"; registrar false "$dia:$falhou"
  fi
  # retenção
  find /backups -mindepth 1 -maxdepth 1 -type d -name '20*' -mtime +"$BACKUP_KEEP_DAYS" -exec rm -rf {} + 2>/dev/null
}

echo "[backup] iniciado: bancos=$DBS hora=${BACKUP_HOUR}h retenção=${BACKUP_KEEP_DAYS} dias"
until pg_isready -q; do sleep 5; done
if [ "$BACKUP_ON_START" = "true" ] && [ ! -d "/backups/$(date +%F)" ]; then fazer_backup; fi
while true; do
  sleep 300
  if [ "$(date +%H)" -eq "$BACKUP_HOUR" ] && [ ! -d "/backups/$(date +%F)" ]; then fazer_backup; fi
done
