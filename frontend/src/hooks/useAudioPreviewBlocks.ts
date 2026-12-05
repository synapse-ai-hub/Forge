import { useCallback, useEffect, useRef } from "react";
import type { ContentBlock, AudioBlock } from "../services/sessionService";
import {
  getSupportedAudioMimeType,
  isSupportedAudioFile,
} from "../utils/fileAttachments";

interface MessageWithBlocks {
  blocks?: ContentBlock[];
}

/**
 * Create audio blocks for local attachment previews and release their blob URLs
 * when the corresponding messages leave the conversation.
 *
 * @param messages - Current conversation messages.
 * @returns A function that creates preview blocks for supported audio files.
 */
export function useAudioPreviewBlocks(
  messages: MessageWithBlocks[],
): (files: File[]) => AudioBlock[] {
  const ownedUrls = useRef<Set<string>>(new Set());

  useEffect(() => {
    const activeUrls = new Set<string>();
    for (const message of messages) {
      for (const block of message.blocks ?? []) {
        if (block.type === "audio" && block.url?.startsWith("blob:")) {
          activeUrls.add(block.url);
        }
      }
    }
    for (const url of ownedUrls.current) {
      if (!activeUrls.has(url)) {
        URL.revokeObjectURL(url);
        ownedUrls.current.delete(url);
      }
    }
  }, [messages]);

  useEffect(
    () => () => {
      for (const url of ownedUrls.current) URL.revokeObjectURL(url);
      ownedUrls.current.clear();
    },
    [],
  );

  return useCallback((files: File[]): AudioBlock[] => {
    return files.flatMap((file) => {
      if (!isSupportedAudioFile(file)) return [];
      const mime = getSupportedAudioMimeType(file);
      if (!mime) return [];
      const url = URL.createObjectURL(file);
      ownedUrls.current.add(url);
      return [{
        type: "audio",
        url,
        file_name: file.name,
        mime,
      }];
    });
  }, []);
}
