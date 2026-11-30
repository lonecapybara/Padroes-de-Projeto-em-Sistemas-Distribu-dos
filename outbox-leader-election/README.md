# Padrões de Projeto em Sistemas Distribuídos — Implementação

Tema 11 (Sistemas Distribuídos — UFAL). Dois padrões implementados em Python,
cada um com a demonstração **antes** e **depois** da aplicação do padrão:

| Padrão | Componentes | Antes | Depois |
|---|---|---|---|
| **Transactional Outbox** | Pedidos (API) → Postgres + tabela `outbox` → Relay → Redis Streams → Estoque | serviço cai entre o COMMIT e a publicação → **evento perdido**, pedido sem reserva | evento gravado na mesma transação → **nenhum evento perdido**; duplicatas do relay ignoradas pelo consumidor idempotente |
| **Leader Election** | 3 Agendadores ↔ Redis (lease) → Cobrança (API + Postgres) | as 3 réplicas rodam o job → **cobrança triplicada** | só o líder cobra; failover em ~TTL; **fencing token** barra o líder antigo depois de uma pausa longa |

## Como rodar (Docker)

Pré-requisito: Docker Desktop.

```bash
docker compose up -d --build                         # sobe tudo (Postgres, Redis e os serviços)
docker compose run --rm demo python -m demo.demo_outbox
docker compose run --rm demo python -m demo.demo_leader
```

Para ver os logs dos serviços ao vivo (bom deixar numa segunda janela na apresentação):

```bash
docker compose logs -f --no-log-prefix pedidos relay estoque                    # Outbox
docker compose logs -f --no-log-prefix cobranca agendador-a agendador-b agendador-c  # Leader Election
```

Os números de cada demo ficam salvos em `resultados/outbox.json` e `resultados/leader.json`.

Para desligar: `docker compose down -v`.

## Como rodar sem Docker

Com Postgres e Redis locais (crie os bancos com `infra/init.sql`):

```bash
pip install -r requirements.txt
python run_local.py            # sobe os 7 processos e reinicia quem "cair"
python -m demo.demo_outbox     # em outro terminal
python -m demo.demo_leader
```

Variáveis: `PG_HOST`, `PG_PORT`, `PG_USER`, `PG_PASSWORD`, `REDIS_URL`.

## Estrutura

```
outbox/pedidos.py     API de pedidos: modo "ingenuo" (escrita dupla) ou "outbox"
outbox/relay.py       lê a outbox (polling + FOR UPDATE SKIP LOCKED), publica e marca
outbox/estoque.py     consumidor (Redis Streams, consumer group); idempotente por event_id
leader/agendador.py   réplica do agendador: lease (SET NX PX), renovação (Lua), fencing token (INCR)
leader/cobranca.py    API de cobrança: aplica o fencing token (recusa token antigo)
demo/                 cenários antes/depois com injeção de falhas
```

## Como as falhas são simuladas

As demos mudam o comportamento dos serviços em tempo real por chaves no Redis
(sem reiniciar nada):

| Chave | Efeito |
|---|---|
| `cfg:outbox:modo` = `ingenuo` / `outbox` | como o serviço de pedidos publica o evento |
| `cfg:estoque:idempotente` = `0` / `1` | consumidor ignora ou não eventos repetidos |
| `cfg:relay:falhar_apos` = N | relay cai depois de publicar o N-ésimo evento, antes de marcar |
| header `x-simular-queda: 1` em `POST /pedidos` | serviço de pedidos cai logo após o COMMIT |
| `cfg:leader:modo` = `sem_eleicao` / `lease` | todas as réplicas rodam o job, ou só o líder |
| `cfg:leader:fencing` = `0` / `1` | serviço de cobrança aplica ou não o fencing token |
| `sim:queda:<NÓ>` = segundos | o agendador cai e fica fora do ar esse tempo |
| `sim:pausa:<NÓ>` = segundos | o agendador "congela" no meio do job (simula pausa de GC) |

## Parâmetros adotados (e por quê)

| Parâmetro | Valor | Justificativa |
|---|---|---|
| Polling do relay | 0,5 s | latência baixa para a demo; em produção, trocar por CDC (ex.: Debezium) se o volume for alto |
| Lote do relay | 50 eventos, `FOR UPDATE SKIP LOCKED` | permite mais de um relay sem publicar o mesmo evento em paralelo |
| TTL do lease | 6 s | curto o bastante para um failover rápido na demo, longo o bastante para tolerar atrasos de rede |
| Renovação | a cada 2 s (TTL/3) | o líder tem duas chances de renovar antes de perder o lease |
| Ciclo do job | 2 s | frequência do agendador; só influencia a demo |
