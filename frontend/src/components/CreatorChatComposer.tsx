import {
  useEffect,
  useRef,
  useState,
  type ChangeEvent,
  type ClipboardEvent,
  type KeyboardEvent,
  type ReactElement,
} from "react";
import { LoaderCircle, Mic, Paperclip, Send, Square, Trash2 } from "lucide-react";
import { configService, type ProvidersResponse } from "../services/configService";
import { recordingToWav } from "../utils/audioRecording";

interface AppliedModelSelection {
  provider: string;
  model: string;
  models: string[];
}

interface CreatorChatComposerProps {
  input: string;
  onInputChange: (value: string) => void;
  onPaste: (event: ClipboardEvent<HTMLTextAreaElement>) => void;
  onKeyDown: (event: KeyboardEvent<HTMLTextAreaElement>) => void;
  onAttach: () => void;
  isStreaming: boolean;
  onCancel: () => void;
  onSend: () => void;
  sendDisabled: boolean;
  recordedAudioFile: File | null;
  onRecordedAudio: (file: File) => boolean;
  onDiscardRecordedAudio: () => void;
  model: string | null;
  provider: string | null;
  onModelApply: (model: string, provider: string) => void;
  onModelSelectionChange: (
    model: string | null,
    provider: string | null,
    pending: boolean,
  ) => void;
}

const MAX_TEXTAREA_HEIGHT = 180;
const MAX_RECORDED_AUDIO_SIZE = 10 * 1024 * 1024;

/**
 * Renders the shared message composer and model controls for creator chats.
 *
 * @param props - Chat state, event handlers, and the active model selection.
 * @returns The creator chat composer.
 */
export function CreatorChatComposer({
  input,
  onInputChange,
  onPaste,
  onKeyDown,
  onAttach,
  isStreaming,
  onCancel,
  onSend,
  sendDisabled,
  recordedAudioFile,
  onRecordedAudio,
  onDiscardRecordedAudio,
  model,
  provider,
  onModelApply,
  onModelSelectionChange,
}: CreatorChatComposerProps): ReactElement {
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const [providers, setProviders] = useState<ProvidersResponse["providers"]>([]);
  const [models, setModels] = useState<string[]>([]);
  const [selectedProvider, setSelectedProvider] = useState(provider ?? "");
  const [selectedModel, setSelectedModel] = useState(model ?? "");
  const [loadingProviders, setLoadingProviders] = useState(true);
  const [loadingModels, setLoadingModels] = useState(Boolean(provider));
  const [selectorError, setSelectorError] = useState<string | null>(null);
  const [audioError, setAudioError] = useState<string | null>(null);
  const [isRecordingAudio, setIsRecordingAudio] = useState(false);
  const [isProcessingAudio, setIsProcessingAudio] = useState(false);
  const audioRecorderRef = useRef<MediaRecorder | null>(null);
  const audioStreamRef = useRef<MediaStream | null>(null);
  const audioChunksRef = useRef<Blob[]>([]);
  const audioBytesRef = useRef(0);
  const audioTooLargeRef = useRef(false);
  const audioRecordingFailedRef = useRef(false);
  const composerMountedRef = useRef(true);
  const onRecordedAudioRef = useRef(onRecordedAudio);
  const providerRequestIdRef = useRef(0);
  const appliedSelectionRef = useRef<AppliedModelSelection>({
    provider: provider ?? "",
    model: model ?? "",
    models: [],
  });

  useEffect(() => {
    const textarea = textareaRef.current;
    if (!textarea) {
      return;
    }

    textarea.style.height = "auto";
    const contentHeight = textarea.scrollHeight;
    textarea.style.height = `${Math.min(contentHeight, MAX_TEXTAREA_HEIGHT)}px`;
    textarea.style.overflowY = contentHeight > MAX_TEXTAREA_HEIGHT ? "auto" : "hidden";
  }, [input]);

  useEffect(() => {
    let cancelled = false;

    const loadSelectors = async (): Promise<void> => {
      try {
        const providerResponse = await configService.getProviders();
        if (providerResponse.status === "error") {
          throw new Error("El servidor no pudo cargar los proveedores.");
        }
        if (cancelled) {
          return;
        }
        setProviders(providerResponse.providers);

        if (providerResponse.providers.length === 0) {
          setSelectorError("No hay proveedores disponibles para seleccionar.");
        }

        if (provider) {
          const modelsResponse = await configService.getModels(provider);
          if (modelsResponse.status === "error") {
            throw new Error("El servidor no pudo cargar los modelos.");
          }
          if (cancelled) {
            return;
          }
          setModels(modelsResponse.models);
          appliedSelectionRef.current = {
            provider,
            model: model ?? "",
            models: modelsResponse.models,
          };
          if (modelsResponse.models.length === 0) {
            setSelectorError("No hay modelos disponibles para este proveedor.");
          }
        }
      } catch (error) {
        if (!cancelled) {
          const message = error instanceof Error ? error.message : "Error desconocido.";
          setSelectorError(`No se pudo cargar el selector de modelos: ${message}`);
        }
      } finally {
        if (!cancelled) {
          setLoadingProviders(false);
          setLoadingModels(false);
        }
      }
    };

    void loadSelectors();

    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    composerMountedRef.current = true;
    return () => {
      composerMountedRef.current = false;
      const recorder = audioRecorderRef.current;
      if (recorder) {
        recorder.ondataavailable = null;
        recorder.onerror = null;
        recorder.onstop = null;
        if (recorder.state !== "inactive") recorder.stop();
      }
      audioStreamRef.current?.getTracks().forEach((track) => track.stop());
      audioStreamRef.current = null;
    };
  }, []);

  useEffect(() => {
    onRecordedAudioRef.current = onRecordedAudio;
  }, [onRecordedAudio]);

  const stopAudioRecording = (): void => {
    const recorder = audioRecorderRef.current;
    if (recorder && recorder.state !== "inactive") recorder.stop();
  };

  const startAudioRecording = async (): Promise<void> => {
    if (isStreaming || isRecordingAudio || isProcessingAudio || recordedAudioFile) return;
    setAudioError(null);
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      setAudioError("Este navegador no permite grabar audio.");
      return;
    }

    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (error: unknown) {
      const denied = error instanceof DOMException && error.name === "NotAllowedError";
      setAudioError(
        denied
          ? "Permití el acceso al micrófono para grabar audio."
          : "No se pudo acceder al micrófono.",
      );
      return;
    }
    if (!composerMountedRef.current) {
      stream.getTracks().forEach((track) => track.stop());
      return;
    }

    const preferredMimeTypes = [
      "audio/webm;codecs=opus",
      "audio/webm",
      "audio/ogg;codecs=opus",
      "audio/ogg",
      "audio/mp4",
    ];
    const mimeType = preferredMimeTypes.find((type) =>
      MediaRecorder.isTypeSupported(type),
    );

    let recorder: MediaRecorder;
    try {
      recorder = mimeType
        ? new MediaRecorder(stream, { mimeType })
        : new MediaRecorder(stream);
    } catch {
      stream.getTracks().forEach((track) => track.stop());
      setAudioError("No se pudo iniciar la grabación de audio.");
      return;
    }

    audioStreamRef.current = stream;
    audioRecorderRef.current = recorder;
    audioChunksRef.current = [];
    audioBytesRef.current = 0;
    audioTooLargeRef.current = false;
    audioRecordingFailedRef.current = false;

    recorder.ondataavailable = (event: BlobEvent) => {
      if (!event.data.size || audioTooLargeRef.current) return;
      audioBytesRef.current += event.data.size;
      if (audioBytesRef.current > MAX_RECORDED_AUDIO_SIZE) {
        audioTooLargeRef.current = true;
        if (recorder.state !== "inactive") recorder.stop();
        return;
      }
      audioChunksRef.current.push(event.data);
    };

    recorder.onerror = () => {
      audioRecordingFailedRef.current = true;
      setAudioError("Se produjo un error durante la grabación.");
      if (recorder.state !== "inactive") recorder.stop();
    };

    recorder.onstop = () => {
      setIsRecordingAudio(false);
      audioStreamRef.current?.getTracks().forEach((track) => track.stop());
      audioStreamRef.current = null;
      if (audioRecorderRef.current === recorder) audioRecorderRef.current = null;

      const chunks = audioChunksRef.current;
      audioChunksRef.current = [];
      if (audioRecordingFailedRef.current) {
        audioRecordingFailedRef.current = false;
        return;
      }
      if (audioTooLargeRef.current) {
        audioTooLargeRef.current = false;
        setAudioError("La grabación supera el límite de 10 MB.");
        return;
      }

      const recordedBlob = new Blob(chunks, {
        type: recorder.mimeType || "audio/webm",
      });
      if (!recordedBlob.size) {
        setAudioError("La grabación de audio está vacía.");
        return;
      }

      setIsProcessingAudio(true);
      void (async (): Promise<void> => {
        try {
          const audioBlob = await recordingToWav(recordedBlob);
          if (!composerMountedRef.current) return;
          if (audioBlob.size > MAX_RECORDED_AUDIO_SIZE) {
            setAudioError("La grabación convertida supera el límite de 10 MB.");
            return;
          }
          const audioFile = new File(
            [audioBlob],
            `recording_${Date.now()}.wav`,
            { type: "audio/wav" },
          );
          if (onRecordedAudioRef.current(audioFile)) setAudioError(null);
        } catch (error: unknown) {
          console.error("Could not normalize the creator audio recording to WAV:", error);
          if (composerMountedRef.current) {
            setAudioError(
              error instanceof Error
                ? error.message
                : "No se pudo preparar la grabación de audio.",
            );
          }
        } finally {
          if (composerMountedRef.current) setIsProcessingAudio(false);
        }
      })();
    };

    try {
      recorder.start(1000);
      setIsRecordingAudio(true);
    } catch {
      audioRecorderRef.current = null;
      stream.getTracks().forEach((track) => track.stop());
      audioStreamRef.current = null;
      setAudioError("No se pudo iniciar la grabación de audio.");
    }
  };

  const handleProviderChange = async (
    event: ChangeEvent<HTMLSelectElement>,
  ): Promise<void> => {
    const nextProvider = event.target.value;
    const requestId = providerRequestIdRef.current + 1;
    providerRequestIdRef.current = requestId;

    setSelectedProvider(nextProvider);
    setSelectedModel("");
    setModels([]);
    setLoadingModels(true);
    setSelectorError(null);
    onModelSelectionChange(null, nextProvider, true);

    try {
      const response = await configService.getModels(nextProvider);
      if (response.status === "error") {
        throw new Error("El servidor no pudo cargar los modelos.");
      }
      if (requestId !== providerRequestIdRef.current) {
        return;
      }
      if (response.models.length === 0) {
        throw new Error("Este proveedor no tiene modelos disponibles.");
      }
      setModels(response.models);
      setLoadingModels(false);
    } catch (error) {
      if (requestId !== providerRequestIdRef.current) {
        return;
      }

      const previousSelection = appliedSelectionRef.current;
      const message = error instanceof Error ? error.message : "Error desconocido.";
      setSelectedProvider(previousSelection.provider);
      setSelectedModel(previousSelection.model);
      setModels(previousSelection.models);
      setLoadingModels(false);
      setSelectorError(`No se pudieron cargar los modelos: ${message}`);
      onModelSelectionChange(
        previousSelection.model || null,
        previousSelection.provider || null,
        false,
      );
    }
  };

  const handleModelChange = (event: ChangeEvent<HTMLSelectElement>): void => {
    const nextModel = event.target.value;
    if (!nextModel || !selectedProvider) {
      return;
    }

    setSelectedModel(nextModel);
    setSelectorError(null);
    appliedSelectionRef.current = {
      provider: selectedProvider,
      model: nextModel,
      models,
    };
    onModelApply(nextModel, selectedProvider);
    onModelSelectionChange(nextModel, selectedProvider, false);
  };

  return (
    <div className="relative rounded-2xl border border-app-border bg-white transition-colors focus-within:border-app-primary focus-within:ring-2 focus-within:ring-app-primary/30">
      <textarea
        ref={textareaRef}
        value={input}
        onChange={(event) => onInputChange(event.target.value)}
        onPaste={onPaste}
        onKeyDown={onKeyDown}
        disabled={isRecordingAudio || isProcessingAudio}
        placeholder={
          isRecordingAudio
            ? "Grabando audio..."
            : isProcessingAudio
              ? "Preparando audio..."
              : "Escribí tu consulta..."
        }
        rows={1}
        className="block min-h-[64px] w-full resize-none overflow-y-auto rounded-t-2xl bg-transparent px-4 pt-3 pb-2 text-app-text placeholder:text-app-text-secondary focus:outline-none"
        style={{ maxHeight: `${MAX_TEXTAREA_HEIGHT}px` }}
      />

      {isRecordingAudio ? (
        <p className="px-4 pb-2 text-xs text-app-text-secondary" role="status">
          Grabando audio; tocá el botón para detener.
        </p>
      ) : isProcessingAudio ? (
        <p className="px-4 pb-2 text-xs text-app-text-secondary" role="status">
          Preparando audio...
        </p>
      ) : recordedAudioFile ? (
        <p className="px-4 pb-2 text-xs text-app-text-secondary" role="status">
          Audio listo para enviar. Usá la papelera para descartarlo y grabar de nuevo.
        </p>
      ) : null}

      <div className="flex items-center gap-2 px-3 pb-3">
        <button
          type="button"
          onClick={onAttach}
          disabled={isRecordingAudio || isProcessingAudio}
          className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-app-primary/10 text-app-primary transition-colors hover:bg-app-primary/20"
          aria-label="Adjuntar archivos"
          title="Adjuntar archivos"
        >
          <Paperclip size={16} />
        </button>

        <div className="flex min-w-0 flex-1 items-center gap-1">
          <select
            value={selectedProvider}
            onChange={(event) => void handleProviderChange(event)}
            disabled={isStreaming || loadingProviders || providers.length === 0}
            className="h-8 w-[112px] max-w-[42%] shrink-0 rounded-lg border border-app-border bg-app-bg-tertiary px-2 text-xs text-app-text disabled:opacity-50 sm:w-[150px]"
            aria-label="Proveedor del modelo del creador"
            title="Proveedor del modelo del creador"
          >
            <option value="" disabled>
              {loadingProviders ? "Cargando..." : "Proveedor"}
            </option>
            {selectedProvider && !providers.some((item) => item.provider === selectedProvider) && (
              <option value={selectedProvider}>{selectedProvider}</option>
            )}
            {providers.map((item) => (
              <option key={item.provider} value={item.provider}>
                {item.label}
              </option>
            ))}
          </select>

          <select
            value={selectedModel}
            onChange={handleModelChange}
            disabled={isStreaming || loadingModels || !selectedProvider || models.length === 0}
            className="h-8 min-w-0 flex-1 rounded-lg border border-app-border bg-app-bg-tertiary px-2 text-xs text-app-text disabled:opacity-50"
            aria-label="Modelo del creador"
            title="Modelo del creador"
          >
            <option value="" disabled>
              {loadingModels ? "Cargando..." : "Modelo"}
            </option>
            {selectedModel && !models.includes(selectedModel) && (
              <option value={selectedModel}>{selectedModel} (actual)</option>
            )}
            {models.map((availableModel) => (
              <option key={availableModel} value={availableModel}>
                {availableModel}
              </option>
            ))}
          </select>
        </div>

        <button
          type="button"
          onClick={
            isRecordingAudio
              ? stopAudioRecording
              : recordedAudioFile
                ? onDiscardRecordedAudio
                : () => void startAudioRecording()
          }
          disabled={
            !isRecordingAudio &&
            (isProcessingAudio || (!recordedAudioFile && isStreaming))
          }
          className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-full transition-colors disabled:cursor-not-allowed disabled:opacity-40 ${
            isRecordingAudio || recordedAudioFile
              ? "bg-red-100 text-red-600 hover:bg-red-200"
              : "bg-app-primary/10 text-app-primary hover:bg-app-primary/20"
          }`}
          aria-label={
            isRecordingAudio
              ? "Detener grabación de audio"
              : isProcessingAudio
                ? "Preparando audio"
                : recordedAudioFile
                  ? "Descartar grabación"
                  : "Grabar audio"
          }
          title={
            isRecordingAudio
              ? "Detener grabación"
              : isProcessingAudio
                ? "Preparando audio..."
                : recordedAudioFile
                  ? "Descartar grabación y volver a grabar"
                  : "Grabar audio"
          }
          aria-pressed={isRecordingAudio}
        >
          {isRecordingAudio ? (
            <Square size={14} />
          ) : isProcessingAudio ? (
            <LoaderCircle size={16} className="animate-spin" />
          ) : recordedAudioFile ? (
            <Trash2 size={15} />
          ) : (
            <Mic size={16} />
          )}
        </button>

        {isStreaming ? (
          <button
            type="button"
            onClick={onCancel}
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-app-primary/20 text-app-primary transition-colors hover:bg-app-primary/30"
            aria-label="Detener generación"
          >
            <Square size={14} />
          </button>
        ) : (
          <button
            type="button"
            onClick={onSend}
            disabled={sendDisabled || isRecordingAudio || isProcessingAudio}
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-gradient-to-r from-app-primary to-app-gradient-secondary transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-40"
            aria-label="Enviar mensaje"
          >
            <Send size={14} className="text-app-primary-text" />
          </button>
        )}
      </div>

      {selectorError && (
        <p className="px-3 pb-2 text-xs text-red-600" role="alert">
          {selectorError}
        </p>
      )}
      {audioError && (
        <p className="px-3 pb-2 text-xs text-red-600" role="alert">
          {audioError}
        </p>
      )}

      {isStreaming && (
        <div
          className="activity-bar pointer-events-none absolute bottom-0 left-0 right-0"
          aria-hidden="true"
        />
      )}
    </div>
  );
}
