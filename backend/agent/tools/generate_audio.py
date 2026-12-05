"""GenerateAudioMixin — native tool generate_audio."""

import base64
import logging
from typing import Any

from backend.agent.utils.contract import make_error_response, make_success_response, zero_usage
from backend.agent.utils.error_logger import log_error

logger = logging.getLogger(__name__)


class GenerateAudioMixin:
    """Native one-shot text-to-speech tool."""

    async def generate_audio(
        self,
        text: str,
        provider: str = "google",
        model: str = "gemini-3.1-flash-tts-preview",
        voice: str | None = None,
    ) -> dict[str, Any]:
        """Generate one-shot speech audio for the assistant's final response.

        Args:
            text: Exact text to synthesize.
            provider: Exact provider ID used by the app: ``LOCAL``, ``groq``,
                ``openrouter``, ``openai``, ``deepseek``, ``xai``, ``xiaomi``,
                ``xiaomi-token-cn``, ``xiaomi-token-sgp``, ``xiaomi-token-ams``,
                ``togetherai``, ``fireworks-ai``, ``cerebras``, ``mistral``,
                ``perplexity``, ``meta``, ``moonshotai``, ``zhipuai``,
                ``alibaba``, ``google`` or ``anthropic``. Use the spelling
                verbatim; for Gemini the value is lowercase ``google``.
                TTS is available through Google and providers with a compatible
                speech endpoint; ``LOCAL`` and ``anthropic`` do not provide one.
                Defaults to ``google``.
            model: TTS model identifier. Defaults to
                ``gemini-3.1-flash-tts-preview``.
            voice: Optional provider voice identifier. For Gemini, choose the
                prebuilt voice by exact name using its complete Voice Library
                profile:
                ``Achernar`` (style Soft; female; high pitch; General American;
                Storyteller & Narrator): Soft, calm, and soothing voice with a
                higher pitch. Recommended for quiet or personal storytelling.
                ``Achird`` (Friendly; male; low; General American; Companion &
                Peer): Friendly, approachable, and warm voice with a
                lower-middle pitch. Recommended for casual walkthroughs or
                vlogs.
                ``Algenib`` (Gravelly; male; low; General American; Storyteller
                & Narrator): Gravelly, grounded, and hard-hitting voice with a
                low pitch. Recommended for dramatic narration or intense
                stories.
                ``Algieba`` (Smooth; male; low; General American; High-Trust
                Advisor): Smooth, relaxed, and polished voice with a low pitch.
                Recommended for corporate videos or polished explainers.
                ``Alnilam`` (Firm; male; low; General American; High-Trust
                Advisor): Firm, direct, and commanding voice with a
                lower-middle pitch. Recommended for authoritative instructions
                or announcements.
                ``Aoede`` (Breezy; female; medium; General American; Video
                Voiceover & Host): Breezy, light, and relaxed voice with a
                medium pitch. Recommended for lifestyle or travel vlogs.
                ``Autonoe`` (Bright; female; medium; General American;
                Advertising Pitch & Commerce): Bright, positive, and
                enthusiastic voice with a medium pitch. Recommended for
                promotions or product feature updates.
                ``Callirrhoe`` (Easy-going; female; medium; General American;
                Companion & Peer): Easy-going, relaxed, and casual voice with a
                medium pitch. Recommended for friendly guides or casual vlogs.
                ``Charon`` (Informative; male; low; General American; News &
                Podcast Host): Informative and steady voice with a low pitch.
                Recommended for technical explainers or documentaries.
                ``Despina`` (Smooth; female; medium; General American;
                Educational Tutor): Smooth, mellow, and polished voice with a
                medium pitch. Recommended for marketing ads or professional
                e-learning.
                ``Enceladus`` (Breathy; male; low; General American;
                Storyteller & Narrator): Breathy, intimate, and soft-spoken
                voice with a low pitch. Recommended for storytelling or
                intimate narrations.
                ``Erinome`` (Clear; female; medium; General American;
                Educational Tutor): Clear, articulate, and precise voice with a
                medium pitch. Recommended for training walkthroughs or
                instructions.
                ``Fenrir`` (Excitable; male; low; General American; Video
                Voiceover & Host): Excitable, high-energy, and passionate voice
                with a lower-middle pitch. Recommended for sports clips or
                energetic intros.
                ``Gacrux`` (Mature; female; medium; General American;
                High-Trust Advisor): Mature, authoritative, and professional
                voice with a medium pitch. Recommended for official
                announcements or serious presentations.
                ``Iapetus`` (Clear; male; low; General American; Tech Support
                Agent): Clear, crisp, and articulate voice with a lower-middle
                pitch. Recommended for help videos or onboarding walkthroughs.
                ``Kore`` (Firm; female; medium; General American; News &
                Podcast Host): Firm, direct, and authoritative voice with a
                medium pitch. Recommended for news reports or official
                messages.
                ``Laomedeia`` (Upbeat; female; high; General American;
                Advertising Pitch & Commerce): Upbeat, energetic, and positive
                voice with a higher pitch. Recommended for sales pitches or
                social media marketing.
                ``Leda`` (Youthful; female; high; General American; Video
                Voiceover & Host): Youthful, vibrant, and energetic voice with
                a higher pitch. Recommended for pop culture updates or gaming
                content.
                ``Orus`` (Firm; male; low; General American; High-Trust
                Advisor): Firm, serious, and no-nonsense voice with a
                lower-middle pitch. Recommended for project reports or safety
                readouts.
                ``Puck`` (Upbeat; male; low; General American; Podcaster):
                Upbeat, energetic, and cheerful voice with a rich, approachable
                tone. Recommended for podcasts, conversational agents,
                entertainment reviews, or ads.
                ``Pulcherrima`` (Forward; neutral; medium; General American;
                Customer Support Agent): Forward, confident, and direct voice
                with a medium pitch. Recommended for sales calls or direct
                prompts.
                ``Rasalgethi`` (Informative; male; medium; General American;
                Educational Tutor): Informative and measured voice with a
                medium pitch. Recommended for history lectures or audiobooks.
                ``Sadachbia`` (Lively; male; low; General American; News &
                Podcast Host): Lively, animated, and engaging voice with a low
                pitch. Recommended for daily digests or podcasts.
                ``Sadaltager`` (Knowledgeable; male; medium; General American;
                Educational Tutor): Knowledgeable and steady voice with a
                medium pitch. Recommended for scientific explanations or deep
                dives.
                ``Schedar`` (Even; male; low; General American; Tech Support
                Agent): Even, balanced, and steady voice with a lower-middle
                pitch. Recommended for neutral scripts or documentation
                readouts.
                ``Sulafat`` (Warm; female; medium; General American; Customer
                Support Agent): Warm, inviting, and comforting voice with a
                medium pitch. Recommended for onboarding screens or warm
                welcomes.
                ``Umbriel`` (Easy-going; male; low; General American; Companion
                & Peer): Easy-going, laid-back, and casual voice with a
                lower-middle pitch. Recommended for reviews or casual
                explainers.
                ``Vindemiatrix`` (Gentle; female; medium; General American;
                Coach & Motivational Guide): Gentle, mild, and calming voice
                with a medium pitch. Recommended for kids content or meditation
                videos.
                ``Zephyr`` (Bright; female; high; General American; Advertising
                Pitch & Commerce): Bright, positive, and forward-looking voice
                with a higher pitch. Recommended for showreels or product
                announcements.
                ``Zubenelgenubi`` (Casual; male; low; General American;
                Companion & Peer): Casual, conversational, and laid-back voice
                with a lower-middle pitch. Recommended for startup updates or
                casual pitches.
                For OpenAI-compatible speech models, common voices are
                ``alloy``, ``ash``, ``ballad``, ``cedar``, ``coral``, ``echo``,
                ``fable``, ``marin``, ``nova``, ``onyx``, ``sage``, ``shimmer``
                and ``verse``; the provider/model may support only a subset.
                When omitted, the provider's default voice is used.

        Returns:
            Unified tool contract. Successful data carries an internal audio
            payload that the agent loop persists and renders as an assistant
            media response rather than forwarding the binary to the LLM.

        Raises:
            No exception escapes; validation and provider failures are returned
            as error contracts.
        """
        try:
            speech_text = (text or "").strip()
            provider_id = (provider or "").strip()
            model_id = (model or "").strip()
            if not speech_text:
                return make_error_response(
                    message="Text is required to generate speech.",
                    usage=zero_usage(),
                )
            if not model_id:
                return make_error_response(
                    message="A TTS model is required.",
                    usage=zero_usage(),
                )

            from backend.agent.utils.provider_keys import PROVIDER_REGISTRY

            provider_types = {
                key: str(value.get("api_type") or "")
                for key, value in PROVIDER_REGISTRY.items()
            }
            provider_types["LOCAL"] = "ollama"
            if provider_id not in provider_types:
                valid_providers = ", ".join(
                    ["LOCAL", *(key for key in provider_types if key != "LOCAL")]
                )
                return make_error_response(
                    message=(
                        f"Unknown provider '{provider_id}'. Use an exact app "
                        f"provider ID: {valid_providers}."
                    ),
                    usage=zero_usage(),
                )
            if provider_types[provider_id] not in ("google", "openai-compatible"):
                return make_error_response(
                    message=(
                        f"Provider '{provider_id}' does not expose a supported "
                        "text-to-speech endpoint."
                    ),
                    usage=zero_usage(),
                )

            from backend.agent.utils.loop_helpers import _tool_call_ctx

            snapshot = _tool_call_ctx.get()
            speech_agent = snapshot.get("agent") if isinstance(snapshot, dict) else None
            if speech_agent is None:
                from backend.instances import agent as speech_agent

            from backend.agent.llm.outputs import generate_speech

            result = await generate_speech(
                speech_agent,
                provider_id,
                model_id,
                speech_text,
                voice=voice or None,
                response_format="mp3",
            )
            if result.get("status") != "success":
                return make_error_response(
                    message=str(result.get("message") or "Speech generation failed."),
                    usage=zero_usage(),
                )

            audio_b64 = result.get("b64")
            audio_data = result.get("audio")
            if not isinstance(audio_b64, str) or not audio_b64:
                if isinstance(audio_data, (bytes, bytearray)) and audio_data:
                    audio_b64 = base64.b64encode(bytes(audio_data)).decode("ascii")
            if not isinstance(audio_b64, str) or not audio_b64:
                return make_error_response(
                    message="The TTS provider returned no audio data.",
                    usage=zero_usage(),
                )

            mime_type = str(result.get("mime") or "audio/mpeg").split(";", 1)[0].strip().lower()
            if mime_type == "audio/l16" and provider_types[provider_id] == "google":
                from backend.agent.llm.outputs import build_wav_bytes

                pcm = base64.b64decode(audio_b64)
                audio_b64 = base64.b64encode(build_wav_bytes(pcm)).decode("ascii")
                mime_type = "audio/wav"
            if mime_type not in {
                "audio/flac",
                "audio/mp4",
                "audio/mpeg",
                "audio/ogg",
                "audio/wav",
                "audio/webm",
            }:
                return make_error_response(
                    message=f"Unsupported TTS audio format returned by provider: {mime_type}.",
                    usage=zero_usage(),
                )

            return make_success_response(
                message="Speech generated successfully.",
                data={
                    "_assistant_audio": {
                        "type": "audio",
                        "b64": audio_b64,
                        "mime": mime_type,
                        "text": speech_text,
                        "provider": provider_id,
                        "model": model_id,
                    }
                },
                usage=zero_usage(),
            )
        except Exception as exc:
            logger.exception("Error in generate_audio: %s", exc)
            log_error(str(exc), source="generate_audio.py:generate_audio")
            return make_error_response(
                message=f"Audio generation failed: {exc}",
                usage=zero_usage(),
            )
