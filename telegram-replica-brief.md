# Telegram réplica de la UI

Telegram pasa a llamar a los endpoints reales (`/api/chat`, `/api/create/*`, `/api/rag/*`, `/api/config/*`, scheduler, billing) con los mismos bytes y validaciones que la UI. Voz y adjuntos con gate por modelo, salida con media a Telegram y comandos actualizados.
