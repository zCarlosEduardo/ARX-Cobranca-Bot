import { test } from "node:test";
import assert from "node:assert/strict";
import { maskToken } from "./mask.ts";

test("token longo mostra 4 no começo e 4 no fim", () => {
  const m = maskToken("eyJhbGciOiJIUzI1NiJ9.payload.assinaturaXk9Q");
  assert.equal(m, "eyJh••••••••Xk9Q");
  assert.ok(!m.includes("payload"));
});

test("token curto não revela o começo", () => {
  assert.equal(maskToken("abcdefgh"), "••••••gh");
  assert.equal(maskToken("abc"), "••••••");
});
