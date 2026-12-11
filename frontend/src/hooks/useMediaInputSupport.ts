import { useEffect, useRef, useState } from "react";
import { configService } from "../services/configService";
import { MODEL_CHANGED_EVENT } from "../utils/customEvents";

export type TextOutputStatus = "checking" | "supported" | "unsupported" | "unknown";

export function getTextOutputBlockMessage(status: TextOutputStatus): string | null {
  switch (status) {
    case "checking":
      return "Verificando si el modelo puede generar texto...";
    case "unsupported":
      return "El modelo seleccionado no genera texto. Elegí otro modelo para iniciar.";
    case "unknown":
      return "No se pudo confirmar que el modelo genere texto; la creación está bloqueada.";
    case "supported":
      return null;
  }
}

/**
 * Load input modality and text-output capabilities for the effective model.
 *
 * @param model - Explicitly selected model, or null to use the current model.
 * @param provider - Explicitly selected provider, or null to use the current provider.
 * @param useCurrentModelFallback - Whether to load the configured current model when selection is empty.
 * @returns The input modality flags, text capability status, and any lookup error.
 */
export function useMediaInputSupport(
  model: string | null,
  provider: string | null,
  useCurrentModelFallback = false,
): {
  imageInputSupported: boolean;
  videoInputSupported: boolean;
  audioInputSupported: boolean;
  textOutputStatus: TextOutputStatus;
  mediaSupportError: string | null;
} {
  const [textOutputCapability, setTextOutputCapability] = useState<{
    model: string | null;
    provider: string | null;
    source: "selected" | "current";
    status: TextOutputStatus;
  }>({
    model: null,
    provider: null,
    source: model && provider ? "selected" : "current",
    status: "checking",
  });
  const [imageInputSupported, setImageInputSupported] = useState(false);
  const [videoInputSupported, setVideoInputSupported] = useState(false);
  const [audioInputSupported, setAudioInputSupported] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [modelChangeRevision, setModelChangeRevision] = useState(0);
  const capabilityRequestRef = useRef(0);

  useEffect(() => {
    if (!useCurrentModelFallback || (model && provider)) return;
    const handleModelChange = () => {
      capabilityRequestRef.current += 1;
      setTextOutputCapability((current) => ({
        ...current,
        source: "current",
        status: "checking",
      }));
      setModelChangeRevision((revision) => revision + 1);
    };
    window.addEventListener(MODEL_CHANGED_EVENT, handleModelChange);
    return () => window.removeEventListener(MODEL_CHANGED_EVENT, handleModelChange);
  }, [model, provider, useCurrentModelFallback]);

  useEffect(() => {
    let cancelled = false;
    const requestId = ++capabilityRequestRef.current;
    const source = model && provider ? "selected" : "current";
    let effectiveModel = model;
    let effectiveProvider = provider;
    setTextOutputCapability((current) => ({ ...current, status: "checking" }));
    setImageInputSupported(false);
    setVideoInputSupported(false);
    setAudioInputSupported(false);
    setError(null);

    const loadCapability = async () => {
      try {
        if ((!effectiveModel || !effectiveProvider) && useCurrentModelFallback) {
          const current = await configService.getModels();
          effectiveModel = current.model;
          effectiveProvider = current.provider;
        }
        if (cancelled || requestId !== capabilityRequestRef.current) return;
        if (!effectiveModel || !effectiveProvider) {
          setTextOutputCapability({
            model: effectiveModel,
            provider: effectiveProvider,
            source,
            status: "unknown",
          });
          return;
        }

        const capabilities = await configService.getModelCapabilities(
          effectiveModel,
          effectiveProvider,
        );
        if (capabilities.status !== "success") {
          throw new Error("The model capability endpoint returned an error.");
        }
        if (cancelled || requestId !== capabilityRequestRef.current) return;
        const modalities = (capabilities.input_modalities ?? []).map(
          (modality) => modality.trim().toLowerCase(),
        );
        setImageInputSupported(modalities.includes("image"));
        setVideoInputSupported(modalities.includes("video"));
        setAudioInputSupported(modalities.includes("audio"));
        const outputModalities = capabilities.output_modalities;
        if (
          capabilities.found === false
          || !Array.isArray(outputModalities)
          || outputModalities.length === 0
        ) {
          setTextOutputCapability({
            model: effectiveModel,
            provider: effectiveProvider,
            source,
            status: "unknown",
          });
        } else {
          const normalizedOutputModalities = outputModalities.map(
            (modality) => modality.trim().toLowerCase(),
          );
          setTextOutputCapability({
            model: effectiveModel,
            provider: effectiveProvider,
            source,
            status: normalizedOutputModalities.includes("text")
              ? "supported"
              : "unsupported",
          });
        }
      } catch (cause) {
        console.error("Could not verify model capabilities:", cause);
        if (cancelled || requestId !== capabilityRequestRef.current) return;
        setImageInputSupported(false);
        setVideoInputSupported(false);
        setAudioInputSupported(false);
        setTextOutputCapability({
          model: effectiveModel,
          provider: effectiveProvider,
          source,
          status: "unknown",
        });
        setError("No se pudo verificar el soporte multimedia; se deshabilitó.");
      }
    };

    void loadCapability();
    return () => {
      cancelled = true;
    };
  }, [model, provider, useCurrentModelFallback, modelChangeRevision]);

  const source = model && provider ? "selected" : "current";
  const capabilityMatchesSelection =
    textOutputCapability.source === source
    && (
      source === "current"
      || (textOutputCapability.model === model && textOutputCapability.provider === provider)
    );
  const textOutputStatus = capabilityMatchesSelection
    ? textOutputCapability.status
    : "checking";

  return {
    imageInputSupported,
    videoInputSupported,
    audioInputSupported,
    textOutputStatus,
    mediaSupportError: error,
  };
}
