import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from "react";
import { KeyRound, Pencil, Plus, Trash2 } from "lucide-react";
import configService, {
  type CredentialsResponse,
  type EnvironmentVariableEntry,
  type SecretEntry,
} from "../services/configService";
import { Button } from "./ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "./ui/dialog";

type CredentialKind = "environment" | "secret";

interface CredentialEditor {
  kind: CredentialKind;
  originalName: string | null;
  name: string;
  value: string;
}

interface CredentialsModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

const emptyCredentials: CredentialsResponse = {
  status: "success",
  environment_variables: [],
  secrets: [],
};

export function CredentialsModal({ open, onOpenChange }: CredentialsModalProps) {
  const [credentials, setCredentials] = useState<CredentialsResponse>(emptyCredentials);
  const [activeKind, setActiveKind] = useState<CredentialKind>("environment");
  const [editor, setEditor] = useState<CredentialEditor | null>(null);
  const [deleting, setDeleting] = useState<{ kind: CredentialKind; name: string } | null>(null);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const tabRefs = useRef<Record<CredentialKind, HTMLButtonElement | null>>({
    environment: null,
    secret: null,
  });

  const loadCredentials = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setCredentials(await configService.getCredentials());
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudieron cargar las credenciales.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (open) void loadCredentials();
    else {
      setEditor(null);
      setDeleting(null);
      setError(null);
      setNotice(null);
    }
  }, [open, loadCredentials]);

  const startEditor = (
    kind: CredentialKind,
    entry?: EnvironmentVariableEntry | SecretEntry,
  ) => {
    setActiveKind(kind);
    setError(null);
    setNotice(null);
    setEditor({
      kind,
      originalName: entry?.name ?? null,
      name: entry?.name ?? "",
      value: entry && "value" in entry ? entry.value : "",
    });
  };

  const selectKind = (kind: CredentialKind) => {
    setActiveKind(kind);
    setEditor(null);
    setDeleting(null);
    setError(null);
  };

  const handleTabKeyDown = (
    event: KeyboardEvent<HTMLButtonElement>,
    currentKind: CredentialKind,
  ) => {
    const kinds: CredentialKind[] = ["environment", "secret"];
    const currentIndex = kinds.indexOf(currentKind);
    let nextIndex: number | null = null;
    if (event.key === "ArrowRight") nextIndex = (currentIndex + 1) % kinds.length;
    if (event.key === "ArrowLeft") nextIndex = (currentIndex - 1 + kinds.length) % kinds.length;
    if (event.key === "Home") nextIndex = 0;
    if (event.key === "End") nextIndex = kinds.length - 1;
    if (nextIndex === null) return;

    event.preventDefault();
    const nextKind = kinds[nextIndex];
    selectKind(nextKind);
    tabRefs.current[nextKind]?.focus();
  };

  const save = async (): Promise<void> => {
    if (!editor) return;
    if (!editor.name.trim() || !editor.value) {
      setError("Completá el nombre y el valor.");
      return;
    }
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const originalName = editor.originalName ?? editor.name.trim();
      if (editor.kind === "environment") {
        await configService.saveEnvironmentVariable(originalName, editor.name.trim(), editor.value);
      } else {
        await configService.saveSecret(originalName, editor.name.trim(), editor.value);
      }
      setEditor(null);
      setNotice(editor.kind === "secret" ? "Secret guardado." : "Variable guardada.");
      await loadCredentials();
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudo guardar la credencial.");
    } finally {
      setSaving(false);
    }
  };

  const remove = async (kind: CredentialKind, name: string): Promise<void> => {
    setError(null);
    setNotice(null);
    try {
      if (kind === "environment") await configService.deleteEnvironmentVariable(name);
      else await configService.deleteSecret(name);
      setDeleting(null);
      setNotice(kind === "secret" ? "Secret eliminado." : "Variable eliminada.");
      await loadCredentials();
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudo eliminar la credencial.");
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="flex h-[min(85vh,680px)] w-[min(900px,calc(100vw-2rem))] flex-col overflow-hidden rounded-xl border border-app-border bg-app-bg p-0 text-app-text">
        <div className="shrink-0 border-b border-app-border px-6 py-5">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-app-text">
              <KeyRound size={18} className="text-app-primary" />
              Credenciales
            </DialogTitle>
            <DialogDescription className="text-left text-app-text-secondary">
              Las tools y los procesos que ejecuta el agente reciben estos valores como variables de entorno.
              Los secrets se cifran y nunca se vuelven a mostrar.
            </DialogDescription>
          </DialogHeader>
        </div>

        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto overscroll-contain p-6">
          {error && <p role="alert" className="rounded-md border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>}
          {notice && <p role="status" className="rounded-md border border-green-300 bg-green-50 px-3 py-2 text-sm text-green-700">{notice}</p>}
          {loading ? (
            <p className="text-sm text-app-text-secondary">Cargando credenciales…</p>
          ) : (
            <>
              <div
                role="tablist"
                aria-label="Tipo de credencial"
                className="flex border-b border-app-border"
              >
                <button
                  ref={(element) => { tabRefs.current.environment = element; }}
                  id="credentials-environment-tab"
                  type="button"
                  role="tab"
                  aria-selected={activeKind === "environment"}
                  aria-controls="credentials-environment-panel"
                  tabIndex={activeKind === "environment" ? 0 : -1}
                  onClick={() => selectKind("environment")}
                  onKeyDown={(event) => handleTabKeyDown(event, "environment")}
                  className={`-mb-px flex items-center gap-2 border-b-2 px-4 py-3 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-app-primary-light ${
                    activeKind === "environment"
                      ? "border-app-primary text-app-primary"
                      : "border-transparent text-app-text-secondary hover:text-app-text"
                  }`}
                >
                  Variables de entorno
                  <span className="rounded-full bg-app-bg-tertiary px-2 py-0.5 text-xs text-app-text-secondary">
                    {credentials.environment_variables.length}
                  </span>
                </button>
                <button
                  ref={(element) => { tabRefs.current.secret = element; }}
                  id="credentials-secret-tab"
                  type="button"
                  role="tab"
                  aria-selected={activeKind === "secret"}
                  aria-controls="credentials-secret-panel"
                  tabIndex={activeKind === "secret" ? 0 : -1}
                  onClick={() => selectKind("secret")}
                  onKeyDown={(event) => handleTabKeyDown(event, "secret")}
                  className={`-mb-px flex items-center gap-2 border-b-2 px-4 py-3 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-app-primary-light ${
                    activeKind === "secret"
                      ? "border-app-primary text-app-primary"
                      : "border-transparent text-app-text-secondary hover:text-app-text"
                  }`}
                >
                  Secrets
                  <span className="rounded-full bg-app-bg-tertiary px-2 py-0.5 text-xs text-app-text-secondary">
                    {credentials.secrets.length}
                  </span>
                </button>
              </div>

              {activeKind === "environment" ? (
                <div
                  id="credentials-environment-panel"
                  role="tabpanel"
                  aria-labelledby="credentials-environment-tab"
                  tabIndex={0}
                  className="pt-4 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-app-primary-light"
                >
                  <CredentialSection
                    title="Variables de entorno"
                    description="Sus valores se muestran y pueden editarse."
                    addLabel="Agregar variable"
                    emptyMessage="No hay variables guardadas. Agregá una para que las tools puedan leerla."
                    entries={credentials.environment_variables}
                    kind="environment"
                    deleting={deleting}
                    onAdd={() => startEditor("environment")}
                    onEdit={(entry) => startEditor("environment", entry)}
                    onDeleteStart={(name) => setDeleting({ kind: "environment", name })}
                    onDeleteCancel={() => setDeleting(null)}
                    onDeleteConfirm={(name) => void remove("environment", name)}
                  />
                </div>
              ) : (
                <div
                  id="credentials-secret-panel"
                  role="tabpanel"
                  aria-labelledby="credentials-secret-tab"
                  tabIndex={0}
                  className="pt-4 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-app-primary-light"
                >
                  <CredentialSection
                    title="Secrets"
                    description="Solo se muestran sus nombres. Para editarlos, reemplazá el valor."
                    addLabel="Agregar secret"
                    emptyMessage="No hay secrets guardados. Agregá uno para que las tools puedan leerlo."
                    entries={credentials.secrets}
                    kind="secret"
                    deleting={deleting}
                    onAdd={() => startEditor("secret")}
                    onEdit={(entry) => startEditor("secret", entry)}
                    onDeleteStart={(name) => setDeleting({ kind: "secret", name })}
                    onDeleteCancel={() => setDeleting(null)}
                    onDeleteConfirm={(name) => void remove("secret", name)}
                  />
                </div>
              )}
            </>
          )}

          {editor && (
            <section className="rounded-lg border border-app-border bg-app-bg-secondary p-4">
              <h3 className="mb-3 text-sm font-semibold text-app-text">
                {editor.originalName
                  ? editor.kind === "secret" ? "Reemplazar secret" : "Editar variable"
                  : editor.kind === "secret" ? "Agregar secret" : "Agregar variable"}
              </h3>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <label className="flex flex-col gap-1 text-xs font-medium text-app-text-secondary">
                  Nombre de {editor.kind === "secret" ? "secret" : "variable"}
                  <input
                    value={editor.name}
                    onChange={(event) => setEditor({ ...editor, name: event.target.value })}
                    placeholder="NOMBRE_DE_CREDENCIAL"
                    autoComplete="off"
                    className="rounded-md border border-app-border bg-app-bg px-3 py-2 text-sm text-app-text outline-none focus:border-app-primary"
                  />
                </label>
                <label className="flex flex-col gap-1 text-xs font-medium text-app-text-secondary sm:col-span-2">
                  {editor.kind === "secret"
                    ? editor.originalName ? "Nuevo valor del secret" : "Valor del secret"
                    : "Valor"}
                  {editor.kind === "environment" ? (
                    <textarea
                      value={editor.value}
                      onChange={(event) => setEditor({ ...editor, value: event.target.value })}
                      placeholder="Ingresá el valor de la variable"
                      rows={3}
                      autoComplete="off"
                      className="resize-y rounded-md border border-app-border bg-app-bg px-3 py-2 font-mono text-sm text-app-text outline-none focus:border-app-primary"
                    />
                  ) : (
                    <input
                      type="password"
                      value={editor.value}
                      onChange={(event) => setEditor({ ...editor, value: event.target.value })}
                      placeholder="Ingresá el valor del secret"
                      autoComplete="new-password"
                      className="rounded-md border border-app-border bg-app-bg px-3 py-2 font-mono text-sm text-app-text outline-none focus:border-app-primary"
                    />
                  )}
                </label>
              </div>
              {editor.kind === "secret" && editor.originalName && (
                <p className="mt-2 text-xs text-app-text-secondary">
                  El valor guardado no se carga en este formulario. Guardar reemplaza el secret anterior.
                </p>
              )}
              <div className="mt-4 flex justify-end gap-2">
                <Button
                  type="button"
                  onClick={() => setEditor(null)}
                  disabled={saving}
                  variant="outline"
                  size="sm"
                >
                  Cancelar
                </Button>
                <Button
                  type="button"
                  onClick={() => void save()}
                  disabled={saving}
                  size="sm"
                >
                  {saving ? "Guardando…" : "Guardar"}
                </Button>
              </div>
            </section>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}

interface CredentialSectionProps {
  title: string;
  description: string;
  addLabel: string;
  emptyMessage: string;
  entries: EnvironmentVariableEntry[] | SecretEntry[];
  kind: CredentialKind;
  deleting: { kind: CredentialKind; name: string } | null;
  onAdd: () => void;
  onEdit: (entry: EnvironmentVariableEntry | SecretEntry) => void;
  onDeleteStart: (name: string) => void;
  onDeleteCancel: () => void;
  onDeleteConfirm: (name: string) => void;
}

function CredentialSection({
  title,
  description,
  addLabel,
  emptyMessage,
  entries,
  kind,
  deleting,
  onAdd,
  onEdit,
  onDeleteStart,
  onDeleteCancel,
  onDeleteConfirm,
}: CredentialSectionProps) {
  return (
    <section className="min-w-0 rounded-lg border border-app-border bg-app-bg-secondary">
      <div className="flex items-start justify-between gap-3 border-b border-app-border p-4">
        <div className="min-w-0">
          <h3 className="text-sm font-semibold text-app-text">{title}</h3>
          <p className="mt-1 text-xs text-app-text-secondary">{description}</p>
        </div>
        <Button
          type="button"
          onClick={onAdd}
          size="sm"
          className="shrink-0 gap-1"
        >
          <Plus size={14} />
          {addLabel}
        </Button>
      </div>
      {entries.length === 0 ? (
        <p className="p-4 text-sm text-app-text-secondary">{emptyMessage}</p>
      ) : (
        <ul className="divide-y divide-app-border">
          {entries.map((entry) => {
            const isDeleting = deleting?.kind === kind && deleting.name === entry.name;
            const environmentEntry = "value" in entry ? entry : null;
            return (
              <li key={entry.name} className="space-y-2 p-4">
                <div className="flex min-w-0 items-center justify-between gap-3">
                  <code className="break-all text-xs font-semibold text-app-text">{entry.name}</code>
                  {isDeleting ? (
                    <div className="flex shrink-0 items-center gap-2">
                      <button
                        type="button"
                        onClick={() => onDeleteConfirm(entry.name)}
                        className="text-xs font-medium text-red-600 hover:underline"
                      >
                        Confirmar
                      </button>
                      <button
                        type="button"
                        onClick={onDeleteCancel}
                        className="text-xs text-app-text-secondary hover:underline"
                      >
                        Cancelar
                      </button>
                    </div>
                  ) : (
                    <div className="flex shrink-0 items-center gap-2">
                      <button
                        type="button"
                        onClick={() => onEdit(entry)}
                        aria-label={kind === "secret" ? `Reemplazar ${entry.name}` : `Editar ${entry.name}`}
                        className="rounded p-1 text-app-text-secondary hover:bg-app-bg-tertiary hover:text-app-primary"
                      >
                        <Pencil size={14} />
                      </button>
                      <button
                        type="button"
                        onClick={() => onDeleteStart(entry.name)}
                        aria-label={`Eliminar ${entry.name}`}
                        className="rounded p-1 text-app-text-secondary hover:bg-red-50 hover:text-red-600"
                      >
                        <Trash2 size={14} />
                      </button>
                    </div>
                  )}
                </div>
                {environmentEntry ? (
                  <pre className="max-h-32 overflow-auto whitespace-pre-wrap break-all rounded bg-app-bg px-2 py-1.5 font-mono text-xs text-app-text">
                    {environmentEntry.value}
                  </pre>
                ) : (
                  <p className="text-xs text-app-text-secondary">Cifrado; el valor nunca se muestra.</p>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
