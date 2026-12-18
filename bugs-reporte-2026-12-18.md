Ok. Ahora quiero que revises otros bugs de mierda. Quiero que esto lo guardes en un md en root, verbatim, con mis indicaciones. Verbatim. Primero vamos a hacer eso. Lo reviso y después revisamos. Solo hacé lo que te pido explícitamente:

1. [Image 1] Revisá los commits previos. Tenía un problema con ollama, seleccionaba ese modelo de qwen, que aceptaba reasoning max, y daba error. En commits previos, en teoría, se corrgió. Pero ahora hay dos errores de mierda: 1. No me está mostrando los niveles de reasoning, solo activado y desactivado. 2. Aparece como desactivado, pero está trabajando reasoning, se ve en la imagen.Revisá ese modelo de ollama, con ollama show, y decime exactamente qué expone y revisá los putos commits previos y decime por qué hace esa poronga. 
2. INFO:     127.0.0.1:52443 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:56439 - "POST /api/heartbeat HTTP/1.1" 200 OK
2026-12-18 12:45:13,462 - backend.routes.telegram - INFO - Active session -> 285a16b4-3dae-4e73-b178-e254db69a786
INFO:     127.0.0.1:60150 - "POST /api/telegram/active-session HTTP/1.1" 200 OK
2026-12-18 12:45:13,476 - backend.routes.chat - INFO - Processing chat request for session_id=285a16b4-3dae-4e73-b178-e254db69a786, turn_number=1
INFO:     127.0.0.1:58173 - "POST /api/chat HTTP/1.1" 200 OK
2026-12-18 12:45:13,479 - backend.agent.loop.agent_loop - INFO - Agent loop started — model: qwen3.5:9b, provider: LOCAL, session: 285a16b4-3dae-4e73-b178-e254db69a786, agent: product-manager, depth: 0, temp: 0.0, top_p: 0.5, reasoning: True
2026-12-18 12:45:13,486 - backend.agent.loop.agent_loop - INFO - Tools available: 38
INFO:     127.0.0.1:60150 - "GET /api/feedback/285a16b4-3dae-4e73-b178-e254db69a786 HTTP/1.1" 200 OK
2026-12-18 12:45:13,570 - backend.agent.loop.agent_loop - INFO - Iteration 1 / 30 — messages in context: 2, tools: 38
INFO:     127.0.0.1:55333 - "GET /api/config/context-window HTTP/1.1" 200 OK
INFO:     127.0.0.1:65163 - "GET /api/events HTTP/1.1" 200 OK
INFO:     127.0.0.1:61679 - "GET /api/config/models/capabilities?model=qwen3.5%3A9b&provider=LOCAL HTTP/1.1" 200 OK
2026-12-18 12:45:15,905 - httpx - INFO - HTTP Request: POST http://localhost:11434/api/chat "HTTP/1.1 200 OK"
2026-12-18 12:45:15,909 - backend.agent.utils.spend_handler - WARNING - Model not found for cost calculation: LOCAL/qwen3.5:9b
INFO:     127.0.0.1:61679 - "POST /api/heartbeat HTTP/1.1" 200 OK
2026-12-18 12:45:24,660 - httpx - INFO - HTTP Request: POST http://localhost:11434/api/chat "HTTP/1.1 200 OK"
INFO:     127.0.0.1:61209 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:51772 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:64034 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:61912 - "POST /api/heartbeat HTTP/1.1" 200 OK
2026-12-18 12:45:57,433 - backend.agent.loop.agent_loop - INFO - USAGE [qwen3.5:9b] prompt=11584 completion=485 total=12069 time=43.86s
2026-12-18 12:45:57,439 - backend.agent.utils.spend_handler - WARNING - Model not found for cost calculation: LOCAL/qwen3.5:9b
2026-12-18 12:45:57,509 - backend.agent.loop.agent_loop - INFO - Iteration 2 / 30 — messages in context: 4, tools: 38
2026-12-18 12:45:58,084 - httpx - INFO - HTTP Request: POST http://localhost:11434/api/chat "HTTP/1.1 200 OK"
2026-12-18 12:46:05,940 - backend.agent.loop.agent_loop - INFO - USAGE [qwen3.5:9b] prompt=11999 completion=118 total=12117 time=8.43s
2026-12-18 12:46:05,944 - backend.agent.utils.spend_handler - WARNING - Model not found for cost calculation: LOCAL/qwen3.5:9b
2026-12-18 12:46:06,485 - httpx2 - INFO - HTTP Request: POST https://generativelanguage.googleapis.com/v1beta/models/gemini-embedding-2:batchEmbedContents "HTTP/1.1 200 OK"
2026-12-18 12:46:07,021 - httpx2 - INFO - HTTP Request: POST https://generativelanguage.googleapis.com/v1beta/models/gemini-embedding-2:countTokens "HTTP/1.1 200 OK"
INFO:     127.0.0.1:50902 - "POST /api/heartbeat HTTP/1.1" 200 OK
2026-12-18 12:46:12,013 - httpx - INFO - HTTP Request: POST http://localhost:11434/api/chat "HTTP/1.1 200 OK"
2026-12-18 12:46:12,057 - backend.agent.loop.agent_loop - INFO - Iteration 3 / 30 — messages in context: 6, tools: 38
2026-12-18 12:46:12,578 - httpx - INFO - HTTP Request: POST http://localhost:11434/api/chat "HTTP/1.1 200 OK"
INFO:     127.0.0.1:59389 - "POST /api/heartbeat HTTP/1.1" 200 OK
2026-12-18 12:46:17,511 - backend.agent.loop.agent_loop - INFO - USAGE [qwen3.5:9b] prompt=12178 completion=75 total=12253 time=5.45s
2026-12-18 12:46:17,516 - backend.agent.utils.spend_handler - WARNING - Model not found for cost calculation: LOCAL/qwen3.5:9b
2026-12-18 12:46:17,985 - httpx2 - INFO - HTTP Request: POST https://generativelanguage.googleapis.com/v1beta/models/gemini-embedding-2:batchEmbedContents "HTTP/1.1 200 OK"
2026-12-18 12:46:18,236 - httpx2 - INFO - HTTP Request: POST https://generativelanguage.googleapis.com/v1beta/models/gemini-embedding-2:countTokens "HTTP/1.1 200 OK"
INFO:     127.0.0.1:50902 - "POST /api/heartbeat HTTP/1.1" 200 OK
2026-12-18 12:46:23,877 - httpx - INFO - HTTP Request: POST http://localhost:11434/api/chat "HTTP/1.1 200 OK"
INFO:     127.0.0.1:55422 - "POST /api/heartbeat HTTP/1.1" 200 OK
2026-12-18 12:46:31,366 - backend.agent.loop.agent_loop - INFO - USAGE [qwen3.5:9b] prompt=18789 completion=107 total=18896 time=13.11s
2026-12-18 12:46:31,371 - backend.agent.utils.spend_handler - WARNING - Model not found for cost calculation: LOCAL/qwen3.5:9b
2026-12-18 12:46:31,378 - backend.agent.utils.loop_helpers - WARNING - Permission denied: tool 'websearch' is not explicitly allowed for the running agent.
2026-12-18 12:46:31,441 - backend.agent.loop.agent_loop - INFO - Iteration 5 / 30 — messages in context: 10, tools: 38
2026-12-18 12:46:31,829 - httpx - INFO - HTTP Request: POST http://localhost:11434/api/chat "HTTP/1.1 200 OK"
INFO:     127.0.0.1:55367 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:64308 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:59531 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:11778 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:11778 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:11778 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:11778 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:11778 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:11778 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:11778 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:11778 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:11778 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:11778 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:11778 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:11778 - "POST /api/heartbeat HTTP/1.1" 200 OK
2026-12-18 12:48:24,913 - backend.agent.loop.agent_loop - INFO - USAGE [qwen3.5:9b] prompt=18876 completion=1583 total=20459 time=113.47s
2026-12-18 12:48:24,921 - backend.agent.utils.spend_handler - WARNING - Model not found for cost calculation: LOCAL/qwen3.5:9b
2026-12-18 12:48:24,993 - backend.agent.loop.agent_loop - INFO - Iteration 6 / 30 — messages in context: 12, tools: 38
2026-12-18 12:48:26,475 - httpx - INFO - HTTP Request: POST http://localhost:11434/api/chat "HTTP/1.1 200 OK"
INFO:     127.0.0.1:56973 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:54161 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:55374 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:54227 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:60363 - "GET /api/user-memory HTTP/1.1" 200 OK
INFO:     127.0.0.1:50237 - "GET /api/config/tools HTTP/1.1" 200 OK
INFO:     127.0.0.1:60363 - "GET /api/user-memory HTTP/1.1" 200 OK
INFO:     127.0.0.1:54875 - "GET /api/config/agents HTTP/1.1" 200 OK
INFO:     127.0.0.1:60422 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:54373 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:57469 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:50703 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:54786 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:57682 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:65099 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:54375 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:54733 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:65087 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:60422 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:54373 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:57469 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:50703 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:54786 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:57682 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:65099 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:54375 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:54733 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:65087 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:60422 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:54373 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:57469 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:50703 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:54786 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:57682 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:65099 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:54375 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:54733 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:65087 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:60422 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:54373 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:57469 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:50703 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:54786 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:57682 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:65099 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:54375 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:54733 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:65087 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:60422 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:54373 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:57469 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:50703 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:54786 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:57682 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:65099 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:54375 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:54733 - "POST /api/heartbeat HTTP/1.1" 200 OK
INFO:     127.0.0.1:65087 - "POST /api/heartbeat HTTP/1.1" 200 OK
<!--PARTE4-->
