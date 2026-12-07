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

Abra `http://localhost:3000/configuracao`. O navegador chama `/api/config/*` no próprio Next; o proxy do lado do servidor (`apps/web/src/app/api/config/[...path]/route.ts`) repassa para a API em `http://127.0.0.1:3101` com o token.

A API e o Next leem o `.env` da raiz:

| Variável | Uso |
| --- | --- |
| `CONFIG_API_TOKEN` | **obrigatória**, 24 caracteres ou mais (`openssl rand -hex 32`). A API não sobe sem ela. O proxy do Next envia o mesmo valor. |
| `CONFIG_WEB_ORIGIN` | única origem com CORS liberado. Opcional: o proxy do Next roda no servidor e não precisa de CORS. Pedidos de navegador vindos de outra origem recebem 403. |
| `CONFIG_API_WRITE_LIMIT` | escritas por minuto por cliente, padrão `60`. Acima disso, 429 com `Retry-After`. |
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `BOT_DB` | conexão com o banco do bot em `PGHOST:PGPORT` (padrão `localhost:5432`). `CONFIG_DATABASE_URL` substitui tudo. |
| `SGA_CHAVE_MESTRA` | mesma chave dos fluxos do n8n: cifra o token do SGA (`pgp_sym_encrypt`) e decifra só para mascarar. Sem ela a seção SGA mostra a situação, mas não salva. |
| `CONFIG_API_PORT`, `CONFIG_API_HOST` | padrão `3101` e `127.0.0.1`. |

No Next: `CONFIG_API_URL` muda o destino do proxy.

## Acesso

- Toda rota exige `Authorization: Bearer <CONFIG_API_TOKEN>`, menos `GET /api/config/health`, que só responde `{ ok }`. Sem token ou com token errado: 401.
- O token é comparado em tempo constante (hash SHA-256 dos dois lados e `timingSafeEqual`), em `src/auth.ts`.
- O token nunca vai ao navegador: a página fala só com o proxy do Next, que acrescenta o header no servidor.
- O proxy não tem login próprio. **O sistema que embute a tela precisa proteger `/configuracao` e `/api/config/*`** com o login dele (por exemplo, no proxy reverso ou no middleware do Next). Quem alcança o proxy tem o mesmo poder do token.
- Escritas (`POST`, `PUT`, `PATCH`, `DELETE`) têm limite por minuto. Atrás do proxy todos os pedidos vêm do mesmo IP, então o limite vale para a tela inteira.

### Trocar o token fixo por JWT (preparado, não implementado)

`src/auth.ts` aceita uma lista de verificadores (`Verifier`); hoje há só o do token fixo. Para o sistema hospedeiro passar um JWT próprio:

1. Defina `CONFIG_API_JWKS_URL` com o endereço do JWKS do hospedeiro.
2. Acrescente em `server.ts` um verificador que valide o JWT com essa chave pública, por exemplo com `jose` (`createRemoteJWKSet` + `jwtVerify`), conferindo `iss`, `aud` e validade. Ele entra na lista ao lado do token fixo, ou no lugar dele.
3. No proxy do Next, repasse o JWT que o hospedeiro entregou (cookie ou header da sessão dele) em vez de `CONFIG_API_TOKEN`.

Com isso cada pedido carrega quem é o usuário, e o limite de taxa pode passar a contar por usuário.

## Embutir em outro sistema

- Tema: `?tema=claro` ou `?tema=escuro` na URL. Sem isso vale a última escolha na própria tela, ou o tema do sistema operacional.
  Trocar em tempo real a partir do sistema pai: `iframe.contentWindow.postMessage({ type: "tema", value: "escuro" }, origem)`.
- Empresa inicial: `?empresa=3`. Seção inicial: `#empresas`, `#grupos`, `#assistente`, `#atendentes`, `#regras` ou `#sga`.
- Deixe a API só na rede interna: quem chama é o proxy do Next (veja "Acesso").

## Rotas

Todas sob `/api/config` e, menos `/health`, com o token. Erros voltam como `{ error, field? }` em português; violações de CHECK/UNIQUE do banco viram mensagens legíveis.

| Seção | Rotas |
| --- | --- |
| Situação | `GET /health` (público, só `{ ok }`), `GET /status` (banco, host e se a chave do SGA existe) |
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
