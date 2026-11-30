"""Serviço de Estoque (consumidor dos eventos de pedido).

Para cada PedidoCriado, cria uma reserva de estoque no seu próprio banco.
Com cfg:estoque:idempotente = 1, registra o event_id na MESMA transação da
reserva e ignora eventos repetidos (entregas duplicadas do relay).
"""
import json
import os
import time

import redis

from comum.infra import cfg, esperar_dependencias, log, pg, rds

BANCO = "estoque_db"
STREAM = "eventos:pedidos"
GRUPO = "estoque"
CONSUMIDOR = os.getenv("CONSUMIDOR", "estoque-1")
SERVICO = "estoque"


def preparar(r) -> None:
    with pg(BANCO) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS reservas (
                id SERIAL PRIMARY KEY,
                pedido_id UUID NOT NULL,
                item TEXT NOT NULL,
                qtd INT NOT NULL,
                event_id TEXT NOT NULL,
                criado_em TIMESTAMPTZ NOT NULL DEFAULT now())""")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS eventos_processados (
                event_id TEXT PRIMARY KEY,
                processado_em TIMESTAMPTZ NOT NULL DEFAULT now())""")
    garantir_grupo(r)


def garantir_grupo(r) -> None:
    try:
        r.xgroup_create(STREAM, GRUPO, id="0", mkstream=True)
    except redis.ResponseError as erro:
        if "BUSYGROUP" not in str(erro):
            raise


def processar(r, msg_id: str, campos: dict) -> None:
    evento = json.loads(campos["dados"])
    event_id = campos["event_id"]
    idempotente = cfg(r, "estoque:idempotente", "0") == "1"

    with pg(BANCO) as conn:
        if idempotente:
            # Registro do evento e reserva no MESMO commit: ou os dois, ou nenhum.
            cur = conn.execute(
                "INSERT INTO eventos_processados (event_id) VALUES (%s) ON CONFLICT DO NOTHING",
                (event_id,))
            if cur.rowcount == 0:
                log(SERVICO, f"evento {event_id[:8]} repetido -> ignorado", "amarelo")
                r.xack(STREAM, GRUPO, msg_id)
                return
        conn.execute(
            "INSERT INTO reservas (pedido_id, item, qtd, event_id) VALUES (%s, %s, %s, %s)",
            (evento["pedido_id"], evento["item"], evento["qtd"], event_id))
    r.xack(STREAM, GRUPO, msg_id)
    log(SERVICO, f"reserva criada p/ pedido {evento['pedido_id'][:8]} (evento {event_id[:8]})", "verde")


def main() -> None:
    esperar_dependencias(BANCO)
    r = rds()
    preparar(r)
    log(SERVICO, "pronto, ouvindo eventos")
    while True:
        try:
            resposta = r.xreadgroup(GRUPO, CONSUMIDOR, {STREAM: ">"}, count=10, block=1000)
            for _stream, mensagens in resposta or []:
                for msg_id, campos in mensagens:
                    processar(r, msg_id, campos)
        except redis.ResponseError as erro:
            if "NOGROUP" in str(erro):  # stream apagado (reset da demo): recria o grupo
                garantir_grupo(r)
            else:
                raise
        except Exception as erro:  # noqa: BLE001
            log(SERVICO, f"erro: {erro}", "amarelo")
            time.sleep(1)


if __name__ == "__main__":
    main()
