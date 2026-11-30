"""Serviço de Pedidos.

Modo "ingenuo": grava o pedido, faz COMMIT e DEPOIS publica o evento no broker
(escrita dupla). Se o processo cair entre as duas operações, o evento se perde.

Modo "outbox": grava o pedido E o evento (na tabela outbox) na MESMA transação.
Quem publica no broker é o relay, em outro processo.
"""
import json
import os
import uuid

from fastapi import FastAPI, Header
from pydantic import BaseModel

from comum.infra import cfg, esperar_dependencias, log, pg, rds

BANCO = "pedidos_db"
STREAM = "eventos:pedidos"
SERVICO = "pedidos"

app = FastAPI(title="Serviço de Pedidos")
r = rds()


class NovoPedido(BaseModel):
    item: str
    qtd: int = 1


@app.on_event("startup")
def criar_tabelas() -> None:
    esperar_dependencias(BANCO)
    with pg(BANCO) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS pedidos (
                id UUID PRIMARY KEY,
                item TEXT NOT NULL,
                qtd INT NOT NULL,
                criado_em TIMESTAMPTZ NOT NULL DEFAULT now())""")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS outbox (
                id UUID PRIMARY KEY,               -- id do evento
                aggregate_id UUID NOT NULL,        -- id do pedido
                tipo TEXT NOT NULL,
                payload JSONB NOT NULL,
                criado_em TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
                publicado_em TIMESTAMPTZ)""")
    log(SERVICO, "pronto")


@app.get("/saude")
def saude() -> dict:
    return {"ok": True}


@app.post("/pedidos", status_code=201)
def criar_pedido(pedido: NovoPedido, x_simular_queda: str | None = Header(default=None)) -> dict:
    modo = cfg(r, "outbox:modo", "ingenuo")
    pedido_id = uuid.uuid4()
    evento = {"event_id": str(uuid.uuid4()), "tipo": "PedidoCriado",
              "pedido_id": str(pedido_id), "item": pedido.item, "qtd": pedido.qtd}

    # 1) Transação local no banco de pedidos
    with pg(BANCO) as conn:
        conn.execute("INSERT INTO pedidos (id, item, qtd) VALUES (%s, %s, %s)",
                     (pedido_id, pedido.item, pedido.qtd))
        if modo == "outbox":
            # Mesmo COMMIT: o evento só existe se o pedido existir, e vice-versa.
            conn.execute(
                "INSERT INTO outbox (id, aggregate_id, tipo, payload) VALUES (%s, %s, %s, %s)",
                (evento["event_id"], pedido_id, evento["tipo"], json.dumps(evento)))
    # <- aqui o COMMIT já aconteceu (fim do bloco "with")
    log(SERVICO, f"pedido {str(pedido_id)[:8]} gravado (COMMIT) [modo={modo}]")

    if x_simular_queda == "1":
        log(SERVICO, "💥 processo caiu logo após o COMMIT", "vermelho")
        os._exit(1)  # queda abrupta, como um kill -9

    # 2) Só no modo ingênuo: publicação direta no broker (segunda escrita)
    if modo == "ingenuo":
        r.xadd(STREAM, {"event_id": evento["event_id"], "dados": json.dumps(evento)})
        log(SERVICO, f"evento {evento['event_id'][:8]} publicado no broker")

    return {"pedido_id": str(pedido_id), "modo": modo}
