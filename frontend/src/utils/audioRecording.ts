const TARGET_SAMPLE_RATE = 16_000;

/**
 * Decode a browser recording and encode it as mono 16-bit PCM WAV.
 *
 * @param recording - Audio blob produced by MediaRecorder.
 * @returns A WAV blob with stable duration and seek metadata.
 * @throws Error if the browser cannot decode the recording.
 */
export async function recordingToWav(recording: Blob): Promise<Blob> {
  if (recording.type.split(";", 1)[0].trim().toLowerCase() === "audio/wav") {
    return recording;
  }
  if (typeof AudioContext === "undefined") {
    throw new Error("Este navegador no puede convertir la grabación a WAV.");
  }

  const context = new AudioContext();
  try {
    const audio = await context.decodeAudioData(await recording.arrayBuffer());
    const frameCount = Math.ceil(
      (audio.length * TARGET_SAMPLE_RATE) / audio.sampleRate,
    );
    const dataSize = frameCount * 2;
    const wav = new ArrayBuffer(44 + dataSize);
    const view = new DataView(wav);
    const writeText = (offset: number, value: string): void => {
      for (let index = 0; index < value.length; index += 1) {
        view.setUint8(offset + index, value.charCodeAt(index));
      }
    };

    writeText(0, "RIFF");
    view.setUint32(4, 36 + dataSize, true);
    writeText(8, "WAVE");
    writeText(12, "fmt ");
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true);
    view.setUint16(22, 1, true);
    view.setUint32(24, TARGET_SAMPLE_RATE, true);
    view.setUint32(28, TARGET_SAMPLE_RATE * 2, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    writeText(36, "data");
    view.setUint32(40, dataSize, true);

    const channels = Array.from(
      { length: audio.numberOfChannels },
      (_, channel) => audio.getChannelData(channel),
    );
    for (let outputIndex = 0; outputIndex < frameCount; outputIndex += 1) {
      const sourcePosition =
        (outputIndex * audio.sampleRate) / TARGET_SAMPLE_RATE;
      const firstIndex = Math.min(Math.floor(sourcePosition), audio.length - 1);
      const secondIndex = Math.min(firstIndex + 1, audio.length - 1);
      const fraction = sourcePosition - firstIndex;
      let sample = 0;
      for (const channel of channels) {
        sample +=
          channel[firstIndex] +
          (channel[secondIndex] - channel[firstIndex]) * fraction;
      }
      sample = Math.max(-1, Math.min(1, sample / channels.length));
      view.setInt16(
        44 + outputIndex * 2,
        sample < 0 ? sample * 0x8000 : sample * 0x7fff,
        true,
      );
    }

    return new Blob([wav], { type: "audio/wav" });
  } finally {
    await context.close();
  }
}
