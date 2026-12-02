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

export function withOptionalMediaAccept(
  documentAccept: string,
  imageInputSupported: boolean,
  videoInputSupported: boolean,
): string {
  return [
    documentAccept,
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

