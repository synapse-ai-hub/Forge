"""Usage and billing commands, including the billing-limit conversation."""

from __future__ import annotations

import logging

from backend.telegram.commands.formatting import format_int_es, format_usd
from backend.telegram.commands.selection import numbered, pick

logger = logging.getLogger(__name__)

class BillingCommandsMixin:
    """``/usage`` and ``/billing``."""

    async def _cmd_usage(self, chat_id: int) -> None:
        """Show usage metrics per provider.

        Numbers reuse the web UI format (BillingTab.tsx: tokens with
        ``toLocaleString()``, costs with ``$`` + ``toFixed(2)``).

        Args:
            chat_id: Telegram chat id.
        """
        try:
            from backend.agent.utils.spend_handler import get_all_spend
            spend = get_all_spend()
            if not spend:
                await self.send_message(chat_id, "No hay datos de uso aún.")
                return
            lines = ["Uso por proveedor/modelo:"]
            total_cost = 0.0
            total_tokens = 0
            for s in spend:
                if not isinstance(s, dict):
                    continue
                provider = s.get("provider") or "?"
                model = s.get("model") or "?"
                try:
                    tokens = int(s.get("total_tokens", 0) or 0)
                except (ValueError, TypeError, OverflowError):
                    tokens = 0
                try:
                    cost = float(s.get("cost_total", 0.0) or 0.0)
                except (ValueError, TypeError):
                    cost = 0.0
                lines.append(f"- {provider}/{model}: {format_int_es(tokens)} tokens, {format_usd(cost)}")
                total_tokens += tokens
                total_cost += cost
            # Plain-text condensation of the _cmd_usage total, not a literal copy of the BillingTab breakdown.
            lines.append(f"\nTotal: {format_int_es(total_tokens)} tokens, {format_usd(total_cost)}")
            await self.send_message(chat_id, "\n".join(lines))
        except Exception as exc:
            logger.warning("Error in /usage: %s", exc)
            await self.send_message(chat_id, "Error al obtener uso.")

    async def _cmd_billing(self, chat_id: int) -> None:
        """Show or configure billing limits.

        Shows current limits and asks what to configure via question-response flow.

        Args:
            chat_id: Telegram chat id.
        """
        try:
            from backend.agent.utils.spend_handler import get_spend_config
            from backend.agent.utils.provider_keys import list_configured

            # Get providers with keys
            configured = list_configured()
            providers_with_keys = [p["provider"] for p in configured if p.get("configured")]

            if not providers_with_keys:
                await self.send_message(chat_id, "No hay proveedores configurados.")
                return

            # Show current limits
            lines = ["Configuración de facturación:"]
            has_limits = False
            for p in providers_with_keys:
                config = get_spend_config(p, None)
                try:
                    limit_raw = config.get("limit_amount", 0) if isinstance(config, dict) else 0
                    limit_amount = float(limit_raw or 0.0)
                except (ValueError, TypeError):
                    limit_amount = 0.0
                if limit_amount > 0:
                    has_limits = True
                    lines.append(f"- {p}: {format_usd(limit_amount)}")

            if not has_limits:
                lines.append("Sin límites configurados")

            await self.send_message(chat_id, "\n".join(lines))
            await self._billing_menu(chat_id)
        except Exception as exc:
            logger.warning("Error in /billing: %s", exc)
            await self.send_message(chat_id, "Error al obtener facturación.")

    _BILLING_OPTIONS = ("Ver gasto actual", "Configurar límite")

    async def _billing_menu(self, chat_id: int, error: str | None = None) -> None:
        """Show the billing menu, keeping the ``/facturacion`` flow alive.

        Args:
            chat_id: Telegram chat id.
            error: Optional error to show before asking again.
        """
        self._awaiting[chat_id] = "billing_menu"
        message = numbered("¿Qué querés hacer?", list(self._BILLING_OPTIONS))
        if error:
            message = f"{error} Probá de nuevo.\n{message}"
        await self.send_message(chat_id, message)

    async def _ask_billing_provider(self, chat_id: int, error: str | None = None) -> None:
        """Ask which provider, keeping the billing flow alive.

        Args:
            chat_id: Telegram chat id.
            error: Optional error to show before asking again.
        """
        try:
            from backend.agent.utils.provider_keys import list_configured
            configured = list_configured()
            providers = [p["provider"] for p in configured if p.get("configured")]
            if not providers:
                await self.send_message(chat_id, "No hay proveedores configurados.")
                return
            self._awaiting[chat_id] = "billing_provider"
            message = numbered("¿Proveedor?", providers)
            if error:
                message = f"{error} Probá de nuevo.\n{message}"
            await self.send_message(chat_id, message)
        except Exception as exc:
            logger.warning("Error al obtener proveedores: %s", exc)
            await self._billing_menu(chat_id, error="Error al obtener proveedores.")

    async def _process_billing_awaiting(self, chat_id: int, cmd: str, text: str) -> None:
        """Process billing awaiting responses.

        Args:
            chat_id: Telegram chat id.
            cmd: Command that is waiting for an answer.
            text: Text the user answered.
        """
        if text.strip().lower() in ("cancelar", "/cancelar", "c"):
            await self.send_message(chat_id, "Cancelado.")
            return

        if cmd == "billing_menu":
            choice = pick(text.strip(), list(self._BILLING_OPTIONS))
            if choice == "Ver gasto actual":
                # Show current spend, then back to the menu (flow stays alive).
                try:
                    from backend.agent.utils.spend_handler import get_all_spend
                    spend = get_all_spend()
                    if not spend:
                        await self.send_message(chat_id, "No hay datos de gasto.")
                    else:
                        lines = ["Gasto actual:"]
                        total_cost = 0.0
                        total_tokens = 0
                        for s in spend:
                            if not isinstance(s, dict):
                                continue
                            provider = s.get("provider") or "?"
                            model = s.get("model") or "?"
                            try:
                                tokens = int(s.get("total_tokens", 0) or 0)
                            except (ValueError, TypeError, OverflowError):
                                tokens = 0
                            try:
                                cost = float(s.get("cost_total", 0.0) or 0.0)
                            except (ValueError, TypeError):
                                cost = 0.0
                            lines.append(f"- {provider}/{model}: {format_int_es(tokens)} tokens, {format_usd(cost)}")
                            total_tokens += tokens
                            total_cost += cost
                        # Plain-text condensation of the _cmd_usage total, not a literal copy of the BillingTab breakdown.
                        lines.append(f"\nTotal: {format_int_es(total_tokens)} tokens, {format_usd(total_cost)}")
                        await self.send_message(chat_id, "\n".join(lines))
                except Exception as exc:
                    logger.warning("Error al obtener gasto: %s", exc)
                    await self.send_message(chat_id, "Error al obtener gasto.")
                await self._billing_menu(chat_id)
            elif choice == "Configurar límite":
                await self._ask_billing_provider(chat_id)
            else:
                await self._billing_menu(chat_id, error="Opción inválida.")
        elif cmd == "billing_provider":
            # Provider selected, ask for model
            try:
                from backend.agent.utils.provider_keys import list_configured
                configured = list_configured()
                providers = [p["provider"] for p in configured if p.get("configured")]
            except Exception:
                providers = []
            provider = pick(text.strip(), providers) or ""
            if not provider:
                await self._ask_billing_provider(
                    chat_id, error=f"Proveedor inválido: '{text.strip()}'."
                )
                return
            self._awaiting[chat_id] = f"billing_model_{provider}"
            await self.send_message(
                chat_id,
                f"¿Modelo para {provider}? (nombre, '-' para nivel proveedor, o 'c' para cancelar)"
            )
        elif cmd.startswith("billing_model_"):
            provider = cmd.replace("billing_model_", "")
            raw_model = text.strip()
            model = None if raw_model in ("", "-") else raw_model
            self._awaiting[chat_id] = f"billing_limit_{provider}_{model or 'all'}"
            await self.send_message(
                chat_id,
                f"Límite en USD para {provider}{('/' + model) if model else ''}? (número o 'c' para cancelar)"
            )
        elif cmd.startswith("billing_limit_"):
            parts = cmd.replace("billing_limit_", "").split("_", 1)
            provider = parts[0]
            model = parts[1] if len(parts) > 1 and parts[1] != "all" else None
            try:
                limit = float(text.strip())
            except ValueError:
                self._awaiting[chat_id] = cmd
                await self.send_message(
                    chat_id, "Monto inválido. Pasame un número (ej.: 10.5), o 'c' para cancelar."
                )
                return
            await self._apply_billing_limit(chat_id, provider, model, limit)

    async def _apply_billing_limit(self, chat_id: int, provider: str, model: str | None, limit: float) -> None:
        """Apply a billing limit through the real billing route.

        On route failure the limit value is asked again (``'c'`` cancels)
        instead of ending the flow.

        Args:
            chat_id: Telegram chat id.
            provider: Provider the limit applies to.
            model: Model the limit applies to, or None for the whole provider.
            limit: Monthly limit in USD.

        Returns:
            None.
        """
        if limit < 0:
            self._awaiting[chat_id] = f"billing_limit_{provider}_{model or 'all'}"
            await self.send_message(
                chat_id, "Monto inválido. Pasame un número mayor o igual a 0 (ej.: 10.5), o 'c' para cancelar."
            )
            return
        scope = f"{provider}{('/' + model) if model else ''}"
        try:
            from backend.routes.billing import create_billing_config

            resp: dict = await create_billing_config(
                provider=provider.strip(), model=model, limit_amount=limit
            )
        except Exception as exc:
            logger.warning("Error setting billing limit: %s", exc)
            self._awaiting[chat_id] = f"billing_limit_{provider}_{model or 'all'}"
            await self.send_message(
                chat_id,
                f"Error al guardar. Pasame de nuevo el límite en USD para {scope} (número o 'c' para cancelar).",
            )
            return
        if not isinstance(resp, dict) or resp.get("status") != "success":
            message: str = "Error al guardar."
            try:
                if isinstance(resp, dict) and resp.get("message"):
                    message = str(resp.get("message"))
            except Exception as exc:
                logger.warning("Error reading billing route message: %s", exc)
            self._awaiting[chat_id] = f"billing_limit_{provider}_{model or 'all'}"
            await self.send_message(
                chat_id,
                f"{message} Pasame de nuevo el límite en USD para {scope} (número o 'c' para cancelar).",
            )
            return
        try:
            from backend.event_bus import event_bus

            await event_bus.emit({
                "type": "telegram_command",
                "command": "facturacion",
                "chat_id": chat_id,
            })
        except Exception as exc:
            logger.warning("No se pudo emitir telegram_command: %s", exc)
        msg: str = f"Límite configurado: {provider}"
        if model:
            msg += f"/{model}"
        msg += f" = {format_usd(limit)}"
        await self.send_message(chat_id, msg)
