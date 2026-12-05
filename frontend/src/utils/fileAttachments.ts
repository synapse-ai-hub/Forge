const IMAGE_MIME_BY_EXTENSION: Record<string, string> = {
  ".gif": "image/gif",
  ".jpeg": "image/jpeg",
  ".jpg": "image/jpeg",
  ".png": "image/png",
  ".webp": "image/webp",
};

const IMAGE_ACCEPT = Object.keys(IMAGE_MIME_BY_EXTENSION).join(",");
const VIDEO_MIME_BY_EXTENSION: Record<string, string> = {
  ".mp4": "video/mp4",
  ".mov": "video/quicktime",
};
const VIDEO_ACCEPT = Object.keys(VIDEO_MIME_BY_EXTENSION).join(",");
const IMAGE_EXTENSION_BY_MIME: Record<string, string> = {
  "image/gif": ".gif",
  "image/jpeg": ".jpg",
  "image/png": ".png",
  "image/webp": ".webp",
};
const AUDIO_MIME_BY_EXTENSION: Record<string, string> = {
  ".flac": "audio/flac",
  ".m4a": "audio/mp4",
  ".mp3": "audio/mpeg",
  ".mpga": "audio/mpeg",
  ".mpeg": "audio/mpeg",
  ".oga": "audio/ogg",
  ".ogg": "audio/ogg",
  ".wav": "audio/wav",
  ".webm": "audio/webm",
};
const AUDIO_MIME_TYPES = new Set([
  "audio/flac",
  "audio/mp4",
  "audio/mpeg",
  "audio/ogg",
  "audio/wav",
  "audio/webm",
]);
const AUDIO_ACCEPT = [
  ...Object.keys(AUDIO_MIME_BY_EXTENSION),
  ...AUDIO_MIME_TYPES,
].join(",");

let lastPastedImageTimestamp = 0;

export function getPastedImageFiles(clipboardData: DataTransfer): File[] {
  return Array.from(clipboardData.items).flatMap((item) => {
    if (item.kind !== "file") return [];
    const file = item.getAsFile();
    if (!file) return [];

    const mimeType = (file.type || item.type).trim().toLowerCase();
    const extension = IMAGE_EXTENSION_BY_MIME[mimeType];
    if (!extension) return [];

    lastPastedImageTimestamp = Math.max(Date.now(), lastPastedImageTimestamp + 1);
    const name = `imagen_${lastPastedImageTimestamp}${extension}`;
    return [new File([file], name, { type: mimeType, lastModified: file.lastModified })];
  });
}

/**
 * Combine document and supported media formats for an attachment picker.
 *
 * @param documentAccept - Accepted document MIME types and extensions.
 * @param imageInputSupported - Whether to include image formats.
 * @param videoInputSupported - Whether to include video formats.
 * @param audioInputSupported - Whether to include audio formats.
 * @returns A comma-separated accept value including audio formats.
 */
export function withOptionalMediaAccept(
  documentAccept: string,
  imageInputSupported: boolean,
  videoInputSupported: boolean,
  audioInputSupported = true,
): string {
  return [
    documentAccept,
    audioInputSupported ? AUDIO_ACCEPT : "",
    imageInputSupported ? IMAGE_ACCEPT : "",
    videoInputSupported ? VIDEO_ACCEPT : "",
  ].filter(Boolean).join(",");
}

export function isSupportedImageFile(file: Pick<File, "name" | "type">): boolean {
  const extension = file.name.slice(file.name.lastIndexOf(".")).toLowerCase();
  const expectedMime = IMAGE_MIME_BY_EXTENSION[extension];
  if (!expectedMime) return false;
  const actualMime = file.type.trim().toLowerCase();
  return !actualMime || actualMime === "application/octet-stream" || actualMime === expectedMime;
}

export function isSupportedVideoFile(file: Pick<File, "name" | "type">): boolean {
  const extension = file.name.slice(file.name.lastIndexOf(".")).toLowerCase();
  const expectedMime = VIDEO_MIME_BY_EXTENSION[extension];
  if (!expectedMime) return false;
  const actualMime = file.type.split(";", 1)[0].trim().toLowerCase();
  return !actualMime || actualMime === "application/octet-stream" || actualMime === expectedMime;
}

/**
 * Validate audio metadata and return its normalized MIME type.
 *
 * @param file - File metadata to validate.
 * @returns A supported audio MIME type, or null when the type is unsupported.
 */
export function getSupportedAudioMimeType(
  file: Pick<File, "name" | "type">,
): string | null {
  const extension = file.name.slice(file.name.lastIndexOf(".")).toLowerCase();
  const expectedMime = AUDIO_MIME_BY_EXTENSION[extension];
  const actualMime = file.type.split(";", 1)[0].trim().toLowerCase();
  if (actualMime.startsWith("video/") || actualMime.startsWith("image/")) return null;
  if (actualMime.startsWith("audio/")) {
    if (!AUDIO_MIME_TYPES.has(actualMime)) return null;
    return expectedMime && expectedMime !== actualMime ? null : actualMime;
  }
  if (actualMime && actualMime !== "application/octet-stream") return null;
  return expectedMime ?? null;
}

/**
 * Check whether an audio file uses a format accepted by the audio pipeline.
 *
 * @param file - File metadata to validate.
 * @returns True when the file has a supported audio MIME type or extension.
 */
export function isSupportedAudioFile(file: Pick<File, "name" | "type">): boolean {
  return getSupportedAudioMimeType(file) !== null;
}

