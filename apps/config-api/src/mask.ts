/** Mostra só o começo e o fim do token: "eyJh••••••••Xk9Q". Tokens curtos mostram só os 2 últimos. */
export function maskToken(token: string): string {
  const t = token.trim();
  if (t.length >= 16) return `${t.slice(0, 4)}••••••••${t.slice(-4)}`;
  if (t.length >= 6) return `••••••${t.slice(-2)}`;
  return "••••••";
}
