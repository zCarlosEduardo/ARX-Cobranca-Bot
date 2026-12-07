-- =====================================================================
-- 0021_grupo_sandbox.sql - Grupo "sandbox": roda o caminho ATIVO completo (pedido, consulta real ao SGA, cards,
-- terceirizada, cadastro), mas nada sai pelo WhatsApp.
--
-- Uso: replay do histórico com o SGA ligado (n8n/tools/replay_historico.py rodar --sga).
-- Trava no banco (não depende dos fluxos): todo envio que nasce de um lote/pedido de grupo sandbox, ou que vai
-- para um grupo sandbox, é gravado como 'simulated'. Isso vale também para os cards e avisos que iriam para
-- OUTROS grupos (Atendimento, Cadastro, terceirizada) e para os alertas técnicos ligados a esses lotes/pedidos.
-- O resumo e os alertas do assistente ignoram pedidos de grupos sandbox.
-- =====================================================================
BEGIN;

ALTER TABLE wa_groups ADD COLUMN IF NOT EXISTS sandbox boolean NOT NULL DEFAULT false;
COMMENT ON COLUMN wa_groups.sandbox IS 'Grupo de teste: caminho ativo completo, mas toda saída ligada a ele vira simulated (0021)';

CREATE OR REPLACE FUNCTION outbox_sandbox_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE v_batch bigint := NEW.batch_id; v_ticket bigint := NEW.ticket_id; v_id bigint;
BEGIN
  IF NEW.state = 'simulated' OR NOT EXISTS (SELECT 1 FROM wa_groups WHERE sandbox) THEN RETURN NEW; END IF;
  IF NEW.key ~ '^alert:(batch|inspection|outbox):[0-9]+$' THEN
    v_id := substring(NEW.key from '[0-9]+$')::bigint;
    IF NEW.key LIKE 'alert:batch:%' THEN v_batch := v_id;
    ELSIF NEW.key LIKE 'alert:inspection:%' THEN SELECT i.ticket_id INTO v_ticket FROM inspections i WHERE i.company_id = NEW.company_id AND i.id = v_id;
    ELSE SELECT o.ticket_id, o.batch_id INTO v_ticket, v_batch FROM outbox o WHERE o.company_id = NEW.company_id AND o.id = v_id;
    END IF;
  END IF;
  IF EXISTS (SELECT 1 FROM wa_groups g WHERE g.company_id = NEW.company_id AND g.sandbox
                AND (g.id = NEW.group_id OR g.group_jid = NEW.destination_jid))
     OR EXISTS (SELECT 1 FROM batches b JOIN wa_groups g ON g.company_id = b.company_id AND g.id = b.group_id AND g.sandbox
                 WHERE b.company_id = NEW.company_id AND b.id = v_batch)
     OR EXISTS (SELECT 1 FROM tickets t JOIN wa_groups g ON g.company_id = t.company_id AND g.id = t.group_id AND g.sandbox
                 WHERE t.company_id = NEW.company_id AND t.id = v_ticket) THEN
    NEW.state := 'simulated';
    NEW.mode := 'shadow';
  END IF;
  RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS trg_outbox_sandbox ON outbox;
CREATE TRIGGER trg_outbox_sandbox BEFORE INSERT OR UPDATE OF state ON outbox
  FOR EACH ROW EXECUTE FUNCTION outbox_sandbox_guard();

INSERT INTO schema_migrations (version, description)
VALUES ('0021', 'grupo sandbox: caminho ativo sem envio (trava no outbox) para replay com SGA')
ON CONFLICT DO NOTHING;
COMMIT;
