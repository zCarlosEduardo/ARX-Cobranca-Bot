"use client";
import { useEffect, useState } from "react";
import { api, ApiError, fmtDate, type ConfigItem, type ConfigList } from "../_lib/api";
import { Field, Icon, Modal, SectionHeader, Switch, useConfirm, useLoad, useToast } from "../_lib/ui";

function show(v: unknown, type: ConfigItem["type"]) {
  if (v === null || v === undefined) return "sem padrão";
  if (type === "bool") return v ? "ligado" : "desligado";
  return typeof v === "string" ? v : JSON.stringify(v);
}

/** Valor do campo (sempre string, exceto bool) a partir do que está no banco ou do padrão. */
function toDraft(it: ConfigItem): string | boolean {
  const v = it.set ? it.value : it.default;
  if (it.type === "bool") return Boolean(v);
  if (it.type === "json") return JSON.stringify(v);
  return v === null || v === undefined ? "" : String(v);
}

function Rule({ cid, it, onSaved }: { cid: number; it: ConfigItem; onSaved: () => void }) {
  const toast = useToast();
  const confirm = useConfirm();
  const [draft, setDraft] = useState<string | boolean>(toDraft(it));
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { setDraft(toDraft(it)); setErr(null); }, [it]);

  const dirty = draft !== toDraft(it);
  const wide = it.type === "longtext" || it.type === "url" || it.type === "text" || it.type === "json";

  const save = async (val = draft) => {
    setBusy(true);
    setErr(null);
    try {
      let value: unknown = val;
      if (it.type === "json") {
        try { value = JSON.parse(String(val)); } catch { throw new ApiError("JSON inválido"); }
      }
      await api(`/companies/${cid}/config/${it.key}`, { method: "PUT", body: { value } });
      toast(`${it.label}: salvo`);
      onSaved();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const remove = async () => {
    const ok = await confirm.ask(`Remover “${it.label}”?`, it.default !== null && it.default !== undefined
      ? <>A chave sai do banco e os fluxos voltam ao padrão: <b>{show(it.default, it.type)}</b>.</>
      : <>A chave sai do banco. Sem ela o fluxo usa o comportamento anterior (sem valor).</>, "Remover");
    if (!ok) return;
    try {
      await api(`/companies/${cid}/config/${it.key}`, { method: "DELETE" });
      toast(`${it.label}: removido, vale o padrão`);
      onSaved();
    } catch (e) {
      toast((e as Error).message, "error");
    }
  };

  const id = `cfg-${it.key}`;
  let control;
  if (it.type === "bool") {
    control = <Switch checked={Boolean(draft)} label={it.label} onChange={(v) => { setDraft(v); save(v); }} disabled={busy} />;
  } else if (it.type === "int") {
    control = (
      <>
        <input id={id} aria-label={it.label} className="inp num mono" type="number" inputMode="numeric" min={it.min} max={it.max} value={String(draft)} aria-invalid={!!err}
          onChange={(e) => setDraft(e.target.value)} onKeyDown={(e) => e.key === "Enter" && dirty && save()} />
        {it.unit && <span className="unit">{it.unit}</span>}
      </>
    );
  } else if (it.type === "longtext" || it.type === "json") {
    control = <textarea id={id} aria-label={it.label} className={`inp ${it.type === "json" ? "mono" : ""}`} value={String(draft)} aria-invalid={!!err} onChange={(e) => setDraft(e.target.value)} />;
  } else {
    control = <input id={id} aria-label={it.label} className={`inp ${it.type === "url" ? "mono" : ""}`} value={String(draft)} aria-invalid={!!err} placeholder={it.type === "url" ? "https://" : ""}
      onChange={(e) => setDraft(e.target.value)} onKeyDown={(e) => e.key === "Enter" && dirty && save()} />;
  }

  return (
    <div className={`rule ${wide ? "wide" : ""}`}>
      <div>
        <div className="l1">
          <label htmlFor={id} className="name" style={{ fontWeight: 500 }}>{it.label}</label>
          {it.set ? <span className="badge green">Definido</span> : <span className="badge outline">Padrão</span>}
        </div>
        {it.help && <p className="muted sm" style={{ marginTop: ".125rem" }}>{it.help}</p>}
        <p className="muted xs meta" title={`Chave no banco: ${it.key}`}>
          {it.type !== "json" && <span>Padrão: {show(it.default, it.type)}{it.unit && it.default !== null ? ` ${it.unit}` : ""}</span>}
          {it.updated_at && <span>Alterado em {fmtDate(it.updated_at)}</span>}
        </p>
        {err && <p className="xs" style={{ color: "var(--destructive)", marginTop: ".25rem" }}>{err}</p>}
      </div>
      <div className="ctl" style={wide ? { width: "100%" } : undefined}>
        <div style={wide ? { flex: 1, display: "flex", gap: ".5rem", alignItems: "center" } : { display: "flex", gap: ".5rem", alignItems: "center" }}>{control}</div>
        {it.type !== "bool" && <button className="btn default sm" disabled={!dirty || busy} onClick={() => save()}>{busy ? "Salvando…" : "Salvar"}</button>}
        {it.set && <button className="btn ghost sm" onClick={remove} title="Remove a chave e volta ao padrão"><Icon name="undo" />Usar padrão</button>}
      </div>
      {confirm.node}
    </div>
  );
}

export function Regras({ cid }: { cid: number }) {
  const toast = useToast();
  const { data, error, reload } = useLoad(() => api<ConfigList>(`/companies/${cid}/config`), [cid]);
  const [nova, setNova] = useState<{ key: string; value: string } | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const addKey = async () => {
    if (!nova) return;
    setErr(null);
    try {
      let value: unknown;
      try { value = JSON.parse(nova.value); } catch { throw new ApiError("Valor precisa ser JSON: número, true/false ou texto entre aspas"); }
      await api(`/companies/${cid}/config/${encodeURIComponent(nova.key.trim())}`, { method: "PUT", body: { value } });
      toast("Chave adicionada");
      setNova(null);
      reload();
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  if (error) return <div className="card"><div className="pad"><div className="banner">{error}</div></div></div>;
  if (!data) return <div className="card"><div className="loading">Carregando…</div></div>;
  const setCount = data.items.filter((i) => i.set).length;

  return (
    <div className="stack">
      <div className="card">
        <SectionHeader title="Regras de cobrança" desc={<>Prazos e comportamentos que o bot segue para esta empresa. Os fluxos leem os valores a cada execução, então a mudança vale na próxima mensagem. {setCount} de {data.items.length} definidos; o resto usa o padrão.</>}>
          <button className="btn outline" onClick={() => { setErr(null); setNova({ key: "", value: "" }); }}><Icon name="plus" />Adicionar chave</button>
        </SectionHeader>
      </div>
      {data.groups.map((g) => {
        const items = data.items.filter((i) => i.group === g);
        if (!items.length) return null;
        return (
          <div className="card" key={g}>
            <div className="hd" style={{ paddingBottom: ".75rem" }}><span className="sec-t">{g}</span></div>
            {items.map((it) => <Rule key={it.key} cid={cid} it={it} onSaved={reload} />)}
          </div>
        );
      })}

      {nova && (
        <Modal title="Adicionar chave" desc="Para chaves que os fluxos leem e que ainda não têm campo nesta tela." onClose={() => setNova(null)} narrow
          footer={<><button className="btn outline" onClick={() => setNova(null)}>Cancelar</button><button className="btn default" disabled={!nova.key.trim() || !nova.value.trim()} onClick={addKey}>Adicionar</button></>}>
          <div className="form">
            {err && <div className="banner">{err}</div>}
            <Field label="Chave" htmlFor="n-key" hint="Minúsculas, números e _">
              <input id="n-key" className="inp mono" value={nova.key} onChange={(e) => setNova({ ...nova, key: e.target.value })} autoFocus />
            </Field>
            <Field label="Valor (JSON)" htmlFor="n-val" hint={<>Ex.: <span className="mono">30</span>, <span className="mono">true</span> ou <span className="mono">&quot;texto&quot;</span></>}>
              <input id="n-val" className="inp mono" value={nova.value} onChange={(e) => setNova({ ...nova, value: e.target.value })} />
            </Field>
          </div>
        </Modal>
      )}
    </div>
  );
}
