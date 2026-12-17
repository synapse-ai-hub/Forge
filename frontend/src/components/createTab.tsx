import { Wrench, Puzzle, Brain, Database, Workflow, FileText } from "lucide-react";
import { useCallback } from "react";
import type { SessionChatConfig } from "../services/sessionService";
import { Button } from "./ui/button";

interface CreateTabProps {
  sessionModel: Pick<SessionChatConfig["model"], "model" | "provider">;
}

export function CreateTab({ sessionModel }: CreateTabProps) {
  const openPage = useCallback((page: string): void => {
    const url = new URL(`${window.location.origin}/${page}`);
    url.searchParams.set("session_model", sessionModel.model);
    url.searchParams.set("session_provider", sessionModel.provider);
    window.open(url.toString(), "_blank", "noopener,noreferrer");
  }, [sessionModel.model, sessionModel.provider]);

  return (
    <div className="flex-1 overflow-y-auto p-4 space-y-4">
      <div className="text-xs font-medium text-app-text-secondary">
        Crear herramientas, skills, agentes, workflows, templates y RAG
      </div>
      <p className="text-[11px] text-app-text-secondary">
        Esta funcionalidad está disponible en modo dev. Selecciona qué tipo de elemento crear y sigue las instrucciones.
      </p>
      <div className="space-y-2">
        <Button className="w-full justify-start gap-2" variant="outline" onClick={() => openPage("tool.html")}>
          <Wrench size={14} />
          Crear Tool
        </Button>
        <Button className="w-full justify-start gap-2" variant="outline" onClick={() => openPage("skill.html")}>
          <Puzzle size={14} />
          Crear Skill
        </Button>
        <Button className="w-full justify-start gap-2" variant="outline" onClick={() => openPage("agent.html")}>
          <Brain size={14} />
          Crear Agente
        </Button>
        <Button className="w-full justify-start gap-2" variant="outline" onClick={() => openPage("workflow.html")}>
          <Workflow size={14} />
          Crear Workflow
        </Button>
        <Button className="w-full justify-start gap-2" variant="outline" onClick={() => openPage("template.html")}>
          <FileText size={14} />
          Crear Template
        </Button>
        <Button className="w-full justify-start gap-2" variant="outline" onClick={() => openPage("rag.html")}>
          <Database size={14} />
          Gestionar RAG
        </Button>
      </div>
    </div>
  );
}

export default CreateTab;