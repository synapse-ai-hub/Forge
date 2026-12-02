import { useEffect, useState } from "react";
import { configService } from "../services/configService";

export function useMediaInputSupport(
  model: string | null,
  provider: string | null,
  useCurrentModelFallback = false,
) {
  const [imageInputSupported, setImageInputSupported] = useState(false);
  const [videoInputSupported, setVideoInputSupported] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [modelChangeRevision, setModelChangeRevision] = useState(0);

  useEffect(() => {
    if (!useCurrentModelFallback || (model && provider)) return;
    const handleModelChange = () => setModelChangeRevision((revision) => revision + 1);
    window.addEventListener("model-changed", handleModelChange);
    return () => window.removeEventListener("model-changed", handleModelChange);
  }, [model, provider, useCurrentModelFallback]);

  useEffect(() => {
    let cancelled = false;
    setImageInputSupported(false);
    setVideoInputSupported(false);
    setError(null);

    const loadCapability = async () => {
      try {
        let effectiveModel = model;
        let effectiveProvider = provider;
        if ((!effectiveModel || !effectiveProvider) && useCurrentModelFallback) {
          const current = await configService.getModels();
          effectiveModel = current.model;
          effectiveProvider = current.provider;
        }
        if (!effectiveModel || !effectiveProvider) return;

        const capabilities = await configService.getModelCapabilities(
          effectiveModel,
          effectiveProvider,
        );
        if (capabilities.status !== "success") {
          throw new Error("The model capability endpoint returned an error.");
        }
        if (!cancelled) {
          const modalities = (capabilities.input_modalities ?? []).map(
            (modality) => modality.trim().toLowerCase(),
          );
          setImageInputSupported(modalities.includes("image"));
          setVideoInputSupported(modalities.includes("video"));
        }
      } catch (cause) {
        console.error("Could not verify media input support:", cause);
        if (!cancelled) {
          setImageInputSupported(false);
          setVideoInputSupported(false);
          setError("No se pudo verificar el soporte multimedia; se deshabilitó.");
        }
      }
    };

    void loadCapability();
    return () => {
      cancelled = true;
    };
  }, [model, provider, useCurrentModelFallback, modelChangeRevision]);

  return { imageInputSupported, videoInputSupported, mediaSupportError: error };
}
