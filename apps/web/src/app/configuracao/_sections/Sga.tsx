"use client";
import { useState } from "react";
import { api, fmtDate, type SgaInfo } from "../_lib/api";
import { Field, Icon, SectionHeader, useConfirm, useLoad, useToast } from "../_lib/ui";

export function Sga({ cid, companyName }: { cid: number; companyName: string }) {
  const toast = useToast();
  const confirm = useConfirm();
  const { data, error, reload } = useLoad(() => api<SgaInfo>(`/companies/${cid}/sga`), [cid]);
  const [token, setToken] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const save = async () => {
    if (data?.configured && !(await confirm.ask("Substituir o token do SGA?", "O token atual é sobrescrito e não dá para recuperar pela tela. As próximas consultas já usam o novo.", "Substituir", false))) return;
    setBusy(true);
    setErr(null);
    try {
      await api(`/companies/${cid}/sga`, { method: "PUT", body: { token } });
      setToken("");
      toast("Token do SGA salvo (cifrado)");
      reload();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const remove = async () => {
    if (!(await confirm.ask("Remover a integração com o SGA?", `O bot de ${companyName} para de consultar boletos e cadastro na Hinova até um novo token ser salvo.`, "Remover integração"))) return;
    try {
      await api(`/companies/${cid}/sga`, { method: "DELETE" });
      toast("Integração removida");
      reload();
    } catch (e) {
      toast((e as Error).message, "error");
    }
  };

  return (
    <div className="card">
      <SectionHeader title="Integração SGA / Hinova" desc="Token da API do SGA usado para consultar associados, boletos e cadastro. Fica cifrado no banco; a tela só mostra o começo e o fim." />
      {error && <div className="pad"><div className="banner">{error}</div></div>}
      {!data && !error && <div className="loading">Carregando…</div>}
      {data && (
        <>
          <div className="pad" style={{ paddingTop: 0 }}>
            <dl className="kv">
              <dt>Situação</dt>
              <dd>{data.configured ? <span className="badge green">Configurado</span> : <span className="badge yellow">Sem token</span>}</dd>
              {data.configured && (
                <>
                  <dt>Token</dt>
                  <dd>{data.masked ? <span className="token">{data.masked}</span> : <span className="muted">{data.decrypt_error ?? "Chave mestra indisponível para mostrar"}</span>}</dd>
                  <dt>Atualizado em</dt>
                  <dd>{fmtDate(data.updated_at)}</dd>
                  <dt>Versão da chave</dt>
                  <dd className="mono">{data.key_version}</dd>
                </>
              )}
            </dl>
            {!data.key_available && <div className="banner" style={{ marginTop: "1rem", marginBottom: 0 }}>A API está sem SGA_CHAVE_MESTRA: dá para ver a situação, mas não para salvar token.</div>}
          </div>
          <div className="ft" style={{ alignItems: "flex-start" }}>
            <div style={{ flex: 1, minWidth: "16rem" }}>
              <Field label={data.configured ? "Substituir token" : "Token do SGA"} htmlFor="sga-token" error={err ?? undefined}
                hint="Cole o token gerado no SGA. Ele não volta a aparecer inteiro.">
                <input id="sga-token" className="inp mono" type="password" autoComplete="off" spellCheck={false} value={token} onChange={(e) => setToken(e.target.value)} placeholder="••••••••••••" aria-invalid={!!err} />
              </Field>
            </div>
            <div style={{ display: "flex", gap: ".5rem", paddingTop: "1.6rem" }}>
              <button className="btn default" disabled={!token.trim() || busy || !data.key_available} onClick={save}><Icon name="key" />{data.configured ? "Substituir" : "Salvar token"}</button>
              {data.configured && <button className="btn destructive" onClick={remove}><Icon name="trash" />Remover</button>}
            </div>
          </div>
        </>
      )}
      {confirm.node}
    </div>
  );
}
