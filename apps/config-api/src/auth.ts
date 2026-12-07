// Acesso à config-api: token Bearer, CORS de uma origem e limite de taxa nas escritas.
import { createHash, timingSafeEqual } from "node:crypto";

/**
 * Verificador plugável: recebe o token do header `Authorization: Bearer …` e diz se ele vale.
 * Hoje há um só, o token fixo de CONFIG_API_TOKEN. Para aceitar o JWT do sistema hospedeiro,
 * acrescente um verificador que valide assinatura e validade contra o JWKS de CONFIG_API_JWKS_URL
 * (veja o README, "Trocar o token fixo por JWT").
 */
export type Verifier = (token: string) => boolean | Promise<boolean>;

const sha256 = (s: string) => createHash("sha256").update(s, "utf8").digest();

/** Compara em tempo constante: os dois lados viram hashes do mesmo tamanho antes do timingSafeEqual. */
export function staticTokenVerifier(expected: string): Verifier {
  const want = sha256(expected);
  return (token) => timingSafeEqual(sha256(token), want);
}

export function bearerToken(header: string | undefined): string | null {
  if (!header) return null;
  const m = /^Bearer\s+(\S+)\s*$/i.exec(header);
  return m ? m[1] : null;
}

/** Aceita o token se algum verificador aceitar. Todos rodam, para o tempo não revelar qual falhou. */
export async function verify(verifiers: Verifier[], token: string | null): Promise<boolean> {
  if (!token) return false;
  let ok = false;
  for (const v of verifiers) {
    try {
      if (await v(token)) ok = true;
    } catch {
      /* verificador com erro conta como recusa */
    }
  }
  return ok;
}

/** Janela fixa por chave: no máximo `limit` pedidos a cada `windowMs`. */
export class RateLimiter {
  private hits = new Map<string, { count: number; reset: number }>();
  private limit: number;
  private windowMs: number;
  private now: () => number;
  constructor(limit: number, windowMs: number, now: () => number = Date.now) {
    this.limit = limit;
    this.windowMs = windowMs;
    this.now = now;
  }

  /** Devolve 0 se pode seguir, ou quantos segundos faltam para liberar. */
  take(key: string): number {
    const t = this.now();
    const cur = this.hits.get(key);
    if (!cur || cur.reset <= t) {
      this.hits.set(key, { count: 1, reset: t + this.windowMs });
      if (this.hits.size > 10_000) this.prune(t);
      return 0;
    }
    if (cur.count >= this.limit) return Math.ceil((cur.reset - t) / 1000);
    cur.count++;
    return 0;
  }

  private prune(t: number) {
    for (const [k, v] of this.hits) if (v.reset <= t) this.hits.delete(k);
  }
}
