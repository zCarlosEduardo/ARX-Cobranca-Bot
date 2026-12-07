import type { Metadata } from "next";
import "./configuracao.css";
import { ConfiguracaoView } from "./ConfiguracaoView";

export const metadata: Metadata = { title: "Configurações do bot" };

// Só o conteúdo da página: sem menu nem layout de app, porque a tela é embutida em outro sistema.
export default function ConfiguracaoPage() {
  return <ConfiguracaoView />;
}
