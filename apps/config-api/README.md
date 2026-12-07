# Tela de configuração (`/configuracao`) e config-api

A página **`/configuracao`** (em `apps/web/src/app/configuracao`) configura o bot direto no banco Postgres do bot (`$BOT_DB`).
Ela é só o conteúdo da página, sem menu nem layout de app, para ser embutida em outro sistema.
A **config-api** (esta pasta) é a API pequena que ela chama: Fastify + `pg` + `zod`.

## Rodar em dev

Com a stack do `infra/compose.dev.yml` de pé (`npm run up`) e o `.env` na raiz:

```powershell
npm run config-api
```

```powershell
npm run dev
```

Abra `http://localhost:3000/configuracao`. O Next repassa `/api/config/*` para a API em `http://127.0.0.1:3101` (veja `apps/web/next.config.ts`).

A API lê do `.env` da raiz:

| Variável | Uso |
| --- | --- |
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `BOT_DB` | conexão com o banco do bot em `PGHOST:PGPORT` (padrão `localhost:5432`). `CONFIG_DATABASE_URL` substitui tudo. |
| `SGA_CHAVE_MESTRA` | mesma chave dos fluxos do n8n: cifra o token do SGA (`pgp_sym_encrypt`) e decifra só para mascarar. Sem ela a seção SGA mostra a situação, mas não salva. |
| `CONFIG_API_PORT`, `CONFIG_API_HOST` | padrão `3101` e `127.0.0.1`. |

No Next: `CONFIG_API_URL` muda o destino do repasse; `NEXT_PUBLIC_CONFIG_API` faz a página chamar a API direto em outro endereço.

## Embutir em outro sistema

- Tema: `?tema=claro` ou `?tema=escuro` na URL. Sem isso vale a última escolha na própria tela, ou o tema do sistema operacional.
  Trocar em tempo real a partir do sistema pai: `iframe.contentWindow.postMessage({ type: "tema", value: "escuro" }, origem)`.
- Empresa inicial: `?empresa=3`. Seção inicial: `#empresas`, `#grupos`, `#assistente`, `#atendentes`, `#regras` ou `#sga`.
- A API não tem autenticação: deixe-a só na rede interna, atrás do sistema que embute a tela.

## Rotas

Todas sob `/api/config`. Erros voltam como `{ error, field? }` em português; violações de CHECK/UNIQUE do banco viram mensagens legíveis.

| Seção | Rotas |
| --- | --- |
| Empresas (`companies`) | `GET /companies` (com `shared_with`: outras empresas no mesmo número), `GET /instances`, `POST /companies`, `PATCH /companies/:id` |
| Grupos e números (`wa_groups`) | `GET/POST /companies/:cid/groups`, `PATCH /companies/:cid/groups/:id` |
| Assistente (`company_config.assistant_name`, `assistant_users`) | `GET /companies/:cid/assistant`, `PUT /companies/:cid/assistant/name`, `POST /companies/:cid/assistant/users`, `PATCH /companies/:cid/assistant/users/:id` |
| Atendentes (`attendants` + `participants`) | `GET/POST /companies/:cid/attendants`, `PATCH /companies/:cid/attendants/:id`, `GET /companies/:cid/participants?q=` |
| Regras (`company_config`) | `GET /companies/:cid/config`, `PUT /companies/:cid/config/:key`, `DELETE /companies/:cid/config/:key` (volta ao padrão) |
| SGA (`company_sga`) | `GET /companies/:cid/sga` (só mascarado), `PUT /companies/:cid/sga` (substitui), `DELETE /companies/:cid/sga` |

"Desativar" é sempre `active = false`; nada é apagado, exceto chaves de `company_config` (sem a chave, o fluxo usa o padrão) e o token do SGA.

Regras que a API aplica antes do banco (migrações 0001–0015):

- Número compartilhado (0015): várias empresas podem usar a mesma instância. Um grupo ou número não pode ficar ativo em duas empresas ativas da mesma instância: o trigger do banco barra ao salvar o grupo, e a API barra ao reativar a empresa ou trocar a instância dela.
- `wa_groups`: grupo termina em `@g.us` e não tem `alt_jid`; número direto é `DDI+DDD+número@s.whatsapp.net`, `alt_jid` opcional em `@lid` e **um único papel**, `support` ou `assistant`. Papéis: `support`, `registration`, `outsourced`, `attendance`, `alert`, `events`, `assistant`.
- `assistant_users`: número ou LID obrigatório; escopo `company` ou `all`. O privado com o assistente é uma linha em `wa_groups` (`kind = 'direct'`, `roles = {assistant}`); a tela cria com o botão **Liberar privado**.
- `attendants`: aponta para `participants`; ao informar número/LID, a API reaproveita o participante existente ou cria um.
- `company_config`: o catálogo com rótulos, tipos, limites e padrões fica em `src/catalog.ts`. Chaves fora dele aparecem em "Outras" como JSON.

## Testes

```powershell
npm test -w apps/config-api
```
