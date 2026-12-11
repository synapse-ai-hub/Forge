"""Update dispatch: routes each update to a command, a pending question or the event bus."""

from __future__ import annotations

import logging

from backend.event_bus import event_bus

logger = logging.getLogger(__name__)

class DispatchMixin:
    """Routes incoming updates and resolves per-chat "awaiting" replies."""

    async def _handle_update(self, update: dict) -> None:
        """Dispatch one Telegram update: attachments, voice messages, commands and text.

        Updates from chats that are not allowed are ignored.

        Args:
            update: The update received from Telegram.
        """
        message = update.get("message") or update.get("edited_message")
        if not message:
            return
        chat_id = message["chat"]["id"]
        text = message.get("text") or ""
        voice = message.get("voice")
        audio = message.get("audio")
        caption = message.get("caption") or ""


        # Whitelist: only allow configured chat ids.
        if chat_id not in self.allowed_chat_ids:
            logger.warning("Telegram update from unauthorized chat_id=%s ignored", chat_id)
            return

        # File attachment (document / photo / video / audio / voice) -> replica UI.
        # Se descargan los bytes y se emiten como files (base64) para que el
        # frontend llame al POST /api/chat real con multipart, igual que la UI.
        if (
            message.get("document")
            or message.get("photo")
            or message.get("video")
            or message.get("video_note")
            or message.get("audio")
            or message.get("voice")
        ):
            await self._handle_chat_media(chat_id, message)
            return

        if not text:
            return

        # "cancelar" aborts any pending question or exits a skill/RAG mode.
        # A lone "c" does the same, but only while something is pending
        # (otherwise it is a normal message).
        lowered = text.strip().lower()
        if lowered in ("cancelar", "/cancelar") or (
            lowered == "c" and (chat_id in self._mode or chat_id in self._awaiting)
        ):
            if chat_id in self._mode:
                await self._exit_mode(chat_id, "Cancelado.")
                return
            if chat_id in self._awaiting:
                self._awaiting.pop(chat_id, None)
                self._mode_data.pop(chat_id, None)
                await self.send_message(chat_id, "Cancelado.")
                # If a conversation download was pending, finish the exit
                # (close the window) since the creation already ended.
                pending = self._pending_download.pop(chat_id, None)
                if pending:
                    await self._close_create_window(chat_id, pending["kind"])
            return

        # "terminar" closes the current skill/RAG creation window.
        if text.strip().lower() == "terminar":
            if chat_id in self._mode:
                await self._exit_mode(chat_id, "Listo. Ventana cerrada.")
            else:
                await self.send_message(chat_id, "No hay ninguna creación en curso.")
            return

        # If in a skill/RAG mode, route the message to the mode handler.
        if chat_id in self._mode:
            await self._handle_mode_message(chat_id, text)
            return

        # If a command is awaiting a reply, treat this message as the answer.
        if chat_id in self._awaiting:
            await self._process_awaiting(chat_id, text)
            return

        if text.startswith("/"):
            await self._handle_command(chat_id, text)
            return

        # Detect skill/RAG creation intent (Telegram as remote control).
        intent = self._detect_intent(text)
        if intent:
            await self._enter_mode(chat_id, intent, text)
            return

        # Normal message -> emit to the frontend. The frontend decides the
        # session: it continues the currently active session (the one the user
        # has open in the web UI) instead of creating a new one. Only the
        # /nueva command starts a fresh conversation.
        # Without a session the pending config (set via config commands
        # before the first message, like the UI pre-first-message panel)
        # travels in the event and is consumed, so the created session uses
        # the same POST /api/chat call the UI makes with its chat_config.

        sid = self._active_session(chat_id)
        pending = None if sid else self._pending.get(chat_id)
        event: dict = {
            "type": "telegram_message",
            "content": text,
            "session_id": sid,
            "chat_id": chat_id,
        }
        if pending is not None:
            event["chat_config"] = pending
        await event_bus.emit(event)

    async def _handle_chat_media(self, chat_id: int, message: dict) -> None:
        """Emit a Telegram media message as UI-equivalent chat files.

        Downloads document/photo/video/video_note/audio/voice bytes and emits
        a ``telegram_message`` with ``files`` (base64) so the frontend calls
        the real ``POST /api/chat`` with multipart, same as the UI. Voice and
        audio use the model audio gate: when the active model supports the
        format they go native; otherwise they are transcribed with Groq
        Whisper like the UI without native audio support.

        Before emitting, the attachments are pre-validated with the same
        limits and model capabilities as ``POST /api/chat`` (single source
        of truth in ``backend.routes.chat`` and
        ``backend.agent.utils.media_inputs``). Rejected files are answered
        in Telegram with the reason in Spanish and the event is not emitted,
        so nothing is lost silently.

        Args:
            chat_id: Telegram chat id.
            message: The Telegram message carrying media.
        """
        import asyncio
        import base64

        from backend.agent.utils.media_inputs import (
            get_audio_mime_type,
            get_image_mime_type,
            get_video_mime_type,
            is_audio_upload,
            is_image_upload,
            is_video_upload,
            model_supports_video_input,
        )
        from backend.routes.chat import (
            MAX_ATTACHMENTS,
            MAX_AUDIO_FILE_SIZE_BYTES,
            MAX_FILE_SIZE_BYTES,
            MAX_TOTAL_SIZE_BYTES,
            MAX_TOTAL_SIZE_MB,
            MAX_VIDEO_FILE_SIZE_BYTES,
        )

        caption = message.get("caption") or message.get("text") or ""
        # RAG mode keeps its upload path.
        if chat_id in self._mode and self._mode[chat_id] == "rag":
            await self._handle_attachment(chat_id, message)
            return
        session_id = self._active_session(chat_id)
        runtime_provider, runtime_model = self._resolve_runtime_model(session_id, chat_id)
        raw_items: list[tuple[str, str, bytes]] = []
        fallback_texts: list[str] = []
        downloaded_any = False
        document = message.get("document")
        photo = message.get("photo")
        video = message.get("video")
        video_note = message.get("video_note")
        audio = message.get("audio")
        voice = message.get("voice")
        candidates: list[tuple[str, str | None, str | None, bool]] = []
        if document:
            candidates.append((
                document.get("file_name") or "archivo",
                document.get("mime_type"),
                document.get("file_id"),
                False,
            ))
        if photo:
            largest = photo[-1] if isinstance(photo, list) and photo else photo
            if isinstance(largest, dict):
                candidates.append(("foto.jpg", "image/jpeg", largest.get("file_id"), False))
        if video and isinstance(video, dict):
            candidates.append((
                video.get("file_name") or "video.mp4",
                video.get("mime_type") or "video/mp4",
                video.get("file_id"),
                False,
            ))
        if video_note and isinstance(video_note, dict):
            candidates.append((
                "video_note.mp4",
                "video/mp4",
                video_note.get("file_id"),
                False,
            ))
        if audio and isinstance(audio, dict):
            candidates.append((
                audio.get("file_name") or "audio.mp3",
                audio.get("mime_type"),
                audio.get("file_id"),
                True,
            ))
        if voice and isinstance(voice, dict):
            candidates.append((
                "nota_de_voz.ogg",
                voice.get("mime_type") or "audio/ogg",
                voice.get("file_id"),
                True,
            ))
        if len([c for c in candidates if c[2]]) > MAX_ATTACHMENTS:
            await self.send_message(
                chat_id,
                f"Se permiten hasta {MAX_ATTACHMENTS} archivos por mensaje.",
            )
            return
        for filename, mime, file_id, is_audio in candidates:
            if not file_id:
                continue
            try:
                content = await self._download_file(file_id)
            except Exception as exc:
                logger.warning("No se pudo descargar el archivo de Telegram: %s", exc)
                await self.send_message(chat_id, f"No pude descargar el archivo: {exc}")
                return
            downloaded_any = True
            declared = mime or "application/octet-stream"
            try:
                if is_audio or is_audio_upload(filename, declared):
                    audio_mime = get_audio_mime_type(filename, declared, content)
                    if audio_mime is None:
                        await self.send_message(
                            chat_id,
                            f"Formato de audio no compatible o ambiguo: {filename}.",
                        )
                        return
                    if not content:
                        await self.send_message(chat_id, f"El audio {filename} está vacío.")
                        return
                    if len(content) > MAX_AUDIO_FILE_SIZE_BYTES:
                        await self.send_message(
                            chat_id,
                            f"El audio {filename} supera el límite de 25 MB.",
                        )
                        return
                    if not await asyncio.to_thread(
                        self._model_supports_audio,
                        runtime_provider,
                        runtime_model,
                        audio_mime,
                        len(content),
                    ):
                        try:
                            transcript = await self._transcribe(content)
                        except Exception as exc:
                            logger.warning("Failed to transcribe voice: %s", exc)
                            await self.send_message(chat_id, "No pude transcribir la nota de voz.")
                            return
                        if transcript.strip():
                            fallback_texts.append(transcript.strip())
                        continue
                    raw_items.append((filename, audio_mime, content))
                elif is_image_upload(filename, declared):
                    image_mime = get_image_mime_type(filename, declared)
                    if image_mime is None:
                        await self.send_message(
                            chat_id,
                            f"Formato de imagen no compatible: {filename}. Usá GIF, JPEG, PNG o WebP.",
                        )
                        return
                    if not content:
                        await self.send_message(chat_id, f"La imagen {filename} está vacía.")
                        return
                    if len(content) > MAX_FILE_SIZE_BYTES:
                        await self.send_message(
                            chat_id,
                            f"El archivo {filename} supera el límite de 10 MB.",
                        )
                        return
                    raw_items.append((filename, image_mime, content))
                elif is_video_upload(filename, declared):
                    video_mime = get_video_mime_type(filename, declared)
                    if video_mime is None:
                        await self.send_message(
                            chat_id,
                            f"Formato de video no compatible: {filename}. Usá MP4 o MOV.",
                        )
                        return
                    if not content:
                        await self.send_message(chat_id, f"El video {filename} está vacío.")
                        return
                    if len(content) > MAX_VIDEO_FILE_SIZE_BYTES:
                        await self.send_message(
                            chat_id,
                            f"El video {filename} supera el límite de 100 MB.",
                        )
                        return
                    raw_items.append((filename, video_mime, content))
                else:
                    raw_items.append((filename, declared, content))
            except Exception as exc:
                logger.warning("No se pudo validar el archivo de Telegram %s: %s", filename, exc)
                await self.send_message(chat_id, f"No pude procesar el archivo {filename}: {exc}")
                return
        if sum(len(content) for _, _, content in raw_items) > MAX_TOTAL_SIZE_BYTES:
            await self.send_message(
                chat_id,
                f"Los archivos superan el límite total de {MAX_TOTAL_SIZE_MB} MB.",
            )
            return
        has_video = any(
            is_video_upload(name, mime) for name, mime, _ in raw_items
        )
        has_audio = any(
            is_audio_upload(name, mime) for name, mime, _ in raw_items
        )
        if has_video and not await asyncio.to_thread(
            model_supports_video_input,
            runtime_provider,
            runtime_model,
        ):
            await self.send_message(
                chat_id,
                "El modelo seleccionado no admite videos de entrada.",
            )
            return
        if has_video and has_audio:
            try:
                from backend.agent.llm.api_type import _resolve_api_type

                _, api_type = _resolve_api_type(runtime_provider)
            except Exception as exc:
                logger.warning("No se pudo resolver el tipo de API: %s", exc)
                api_type = ""
            if api_type == "openai-compatible":
                await self.send_message(
                    chat_id,
                    "El endpoint de OpenAI usado para video no admite "
                    "entrada de audio en la misma solicitud.",
                )
                return
        items: list[dict] = [
            {
                "name": filename,
                "mime": mime,
                "b64": base64.b64encode(content).decode("ascii"),
            }
            for filename, mime, content in raw_items
        ]
        text = "\n".join([caption.strip(), *fallback_texts]).strip() if (caption or fallback_texts) else ""
        if not items and not text:
            if downloaded_any:
                await self.send_message(
                    chat_id,
                    "No pude obtener contenido de los archivos recibidos.",
                )
            return
        pending = None if session_id else self._pending.get(chat_id)
        media_event: dict = {
            "type": "telegram_message",
            "content": text,
            "session_id": session_id,
            "chat_id": chat_id,
            "files": items,
        }
        if pending is not None:
            media_event["chat_config"] = pending
        await event_bus.emit(media_event)

    def _resolve_runtime_model(
        self, session_id: str | None, chat_id: int | None = None
    ) -> tuple[str, str]:
        """Resolve the provider and model for the Telegram session.

        With a session it reads the persisted chat config. Without a
        session (first message) it mirrors the UI pre-first-message panel:
        the pending config set via Telegram commands, else the UI defaults
        for a new chat, never the global agent.

        Args:
            session_id: The active session id, or None.
            chat_id: Telegram chat id used to read the pending config.

        Returns:
            The provider and model pair.
        """
        if session_id:
            try:
                from backend.agent.utils.chat_helpers import read_chat_config

                cfg = read_chat_config(session_id, None)
                provider = (cfg.model.provider or "").strip()
                model = (cfg.model.model or "").strip()
                if provider and model:
                    return provider, model
            except Exception as exc:
                logger.warning("No se pudo leer chat_config de Telegram: %s", exc)
        if chat_id is not None:
            try:
                pending = self._pending.get(chat_id)
                if pending is not None:
                    from backend.agent.session_config import SessionChatConfig

                    cfg = SessionChatConfig.model_validate(pending)
                    provider = (cfg.model.provider or "").strip()
                    model = (cfg.model.model or "").strip()
                    if provider and model:
                        return provider, model
            except Exception as exc:
                logger.warning("No se pudo leer pending de Telegram: %s", exc)
        try:
            from backend.agent.session_config import (
                SessionChatConfig,
                default_chat_config,
            )

            cfg = SessionChatConfig.model_validate(default_chat_config())
            provider = (cfg.model.provider or "").strip()
            model = (cfg.model.model or "").strip()
            if provider and model:
                return provider, model
        except Exception as exc:
            logger.warning("No se pudo leer defaults de chat_config: %s", exc)
        return "google", "gemini-3.5-flash-lite"

    @staticmethod
    def _model_supports_audio(provider: str, model: str, mime: str, size: int) -> bool:
        """Check native audio support for a Telegram voice/audio upload.

        Args:
            provider: The runtime provider.
            model: The runtime model.
            mime: The audio MIME type.
            size: The audio size in bytes.

        Returns:
            True when the model accepts the audio natively.
        """
        try:
            from backend.agent.utils.media_inputs import model_supports_audio_input

            return bool(model_supports_audio_input(provider, model, mime, size))
        except Exception:
            return False

    async def _handle_command(self, chat_id: int, text: str) -> None:
        """Run a ``/command`` sent by the user.

        Args:
            chat_id: Telegram chat id.
            text: Text of the message, starting with the command.
        """
        parts = text.split()
        cmd = parts[0].lower()
        arg = " ".join(parts[1:]) if len(parts) > 1 else ""


        if cmd == "/nueva":
            self._session[chat_id] = None
            self._clear_pending(chat_id)
            try:
                self.session_manager.set_config("active_session", "")
            except Exception as exc:
                logger.warning("No se pudo limpiar la sesión activa: %s", exc)

            await event_bus.emit({
                "type": "telegram_command",
                "command": "nueva",
                "chat_id": chat_id,
            })
        elif cmd == "/detener":
            await event_bus.emit({
                "type": "telegram_command",
                "command": "detener",
                "chat_id": chat_id,
            })
        elif cmd == "/sesiones":
            await self._cmd_sesiones(chat_id)
        elif cmd == "/usar":
            await self._cmd_usar(chat_id)
        elif cmd == "/cancelar":
            self._awaiting.pop(chat_id, None)
            self._mode_data.pop(chat_id, None)
            await self.send_message(chat_id, "Cancelado.")
        elif cmd == "/actual":
            await self._cmd_actual(chat_id)
        elif cmd == "/agente":
            await self._cmd_agente(chat_id, arg or None)
        elif cmd == "/recursos":
            await self._cmd_recursos(chat_id, arg or None)
        elif cmd == "/workflows":
            await self._cmd_workflows(chat_id)
        elif cmd == "/workflow":
            await self._cmd_workflow(chat_id, arg or None)
        elif cmd == "/contexto":
            await self._cmd_contexto(chat_id)
        elif cmd == "/borrar":
            await self._cmd_borrar(chat_id)
        elif cmd == "/renombrar":
            await self._cmd_renombrar(chat_id, arg or None)
        elif cmd == "/proveedor":
            await self._cmd_proveedor(chat_id)
        elif cmd == "/modelo":
            await self._cmd_modelo(chat_id)
        elif cmd == "/parametros":
            await self._cmd_parametros(chat_id, arg or None)
        elif cmd == "/router":
            await self._cmd_router(chat_id, arg or None)
        elif cmd == "/decision":
            await self._cmd_decision(chat_id, arg or None)
        elif cmd == "/verbose":
            await self._cmd_verbose(chat_id, arg or None)
        elif cmd == "/limite":
            await self._cmd_limite(chat_id, arg or None)
        elif cmd == "/feedback":
            await self._cmd_feedback(chat_id, arg or None)
        elif cmd == "/exportar":
            await self._cmd_exportar(chat_id)
        elif cmd == "/historial":
            await self._cmd_historial(chat_id, arg or None)
        elif cmd == "/mcp":
            await self._cmd_mcp(chat_id, arg or None)
        elif cmd == "/rag":
            await self._cmd_rag(chat_id)
        elif cmd == "/notificaciones":
            await self._cmd_notificaciones(chat_id, arg or None)
        elif cmd == "/metricas":
            await self._cmd_metricas(chat_id)
        elif cmd == "/skills":
            await self._cmd_skills(chat_id)
        elif cmd == "/tools":
            await self._cmd_tools(chat_id)
        elif cmd == "/agentes":
            await self._cmd_agentes(chat_id)
        elif cmd == "/crear":
            await self._cmd_crear(chat_id, arg)
        elif cmd == "/archivo":
            await self._cmd_archivo(chat_id, arg)
        elif cmd == "/agenda":
            await self._cmd_agenda(chat_id)
        elif cmd == "/agendar":
            await self._cmd_agendar(chat_id, arg)
        elif cmd == "/horario":
            await self._cmd_horario(chat_id, arg)
        elif cmd == "/eliminar_tarea":
            await self._cmd_eliminar_tarea(chat_id, arg)
        elif cmd == "/uso":
            await self._cmd_usage(chat_id)
        elif cmd == "/facturacion":
            await self._cmd_billing(chat_id)
        elif cmd in ("/ayuda", "/help"):
            await self._cmd_ayuda(chat_id)
        else:
            await self.send_message(chat_id, f"Comando desconocido: {cmd}")

    async def _process_awaiting(self, chat_id: int, text: str) -> None:
        """Process a reply given while a command is awaiting an argument.

        Args:
            chat_id: Telegram chat id.
            text: Text the user answered.
        """
        cmd = self._awaiting.pop(chat_id, None)
        if not cmd:
            return

        if text.strip().lower() in ("cancelar", "/cancelar", "c"):
            self._mode_data.pop(chat_id, None)
            await self.send_message(chat_id, "Cancelado.")
            return
        if cmd == "usar":
            await self._cmd_usar(chat_id, text)
        elif cmd == "borrar":
            await self._cmd_borrar(chat_id, text)
        elif cmd == "renombrar":
            await self._cmd_renombrar(chat_id, text)
        elif cmd == "agente":
            await self._cmd_agente(chat_id, text)
        elif cmd == "recursos_campo":
            await self._process_recursos_campo(chat_id, text)
        elif cmd == "recursos_valor":
            await self._process_recursos_valor(chat_id, text)
        elif cmd == "workflow_nombre":
            await self._process_workflow_nombre(chat_id, text)
        elif cmd == "workflow_accion":
            await self._process_workflow_accion(chat_id, text)
        elif cmd == "workflow_eliminar":
            await self._process_workflow_eliminar(chat_id, text)
        elif cmd == "proveedor":
            await self._cmd_proveedor(chat_id, text)
        elif cmd == "modelo":
            await self._cmd_modelo(chat_id, text)
        elif cmd == "crear":
            await self._cmd_crear(chat_id, text)
        elif cmd == "archivo":
            await self._cmd_archivo(chat_id, text)
        elif cmd == "descargar":
            await self._handle_download_question(chat_id, text)
        elif cmd == "descargar_path":
            await self._handle_download_path(chat_id, text)
        elif cmd.startswith("agenda_"):
            await self._process_agenda_awaiting(chat_id, cmd, text)
        elif cmd.startswith("horario_"):
            await self._process_horario_awaiting(chat_id, cmd, text)
        elif cmd == "eliminar_tarea_num":
            await self._eliminar_tarea_num(chat_id, text)
        elif cmd == "feedback":
            await self._process_feedback(chat_id, text)
        elif cmd in ("mcp_server", "mcp_action", "mcp_confirm"):
            await self._process_mcp_awaiting(chat_id, cmd, text)
        elif cmd.startswith("billing_"):
            await self._process_billing_awaiting(chat_id, cmd, text)
