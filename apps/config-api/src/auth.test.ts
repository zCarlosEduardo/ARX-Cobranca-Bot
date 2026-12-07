import assert from "node:assert/strict";
import { test } from "node:test";
import { bearerToken, RateLimiter, staticTokenVerifier, verify } from "./auth.ts";

test("bearerToken lê só o formato Bearer", () => {
  assert.equal(bearerToken("Bearer abc123"), "abc123");
  assert.equal(bearerToken("bearer abc123"), "abc123");
  assert.equal(bearerToken("Basic abc123"), null);
  assert.equal(bearerToken("Bearer"), null);
  assert.equal(bearerToken(undefined), null);
});

test("token fixo: aceita o certo e recusa errado, vazio e de outro tamanho", async () => {
  const v = [staticTokenVerifier("segredo-de-teste-123")];
  assert.equal(await verify(v, "segredo-de-teste-123"), true);
  assert.equal(await verify(v, "segredo-de-teste-124"), false);
  assert.equal(await verify(v, "x"), false);
  assert.equal(await verify(v, null), false);
});

test("verificador que lança erro conta como recusa", async () => {
  const v = [() => { throw new Error("jwks fora do ar"); }, staticTokenVerifier("ok-ok-ok")];
  assert.equal(await verify(v, "ok-ok-ok"), true);
  assert.equal(await verify(v, "outro"), false);
});

test("limite de taxa por janela", () => {
  let now = 0;
  const rl = new RateLimiter(2, 60_000, () => now);
  assert.equal(rl.take("a"), 0);
  assert.equal(rl.take("a"), 0);
  assert.equal(rl.take("a"), 60);
  assert.equal(rl.take("b"), 0);
  now = 60_000;
  assert.equal(rl.take("a"), 0);
});
