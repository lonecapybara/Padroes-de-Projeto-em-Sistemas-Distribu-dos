"""Relay (publicador) do Transactional Outbox.

Lê da tabela outbox os eventos ainda não publicados (polling), publica cada um
no broker e marca como publicado. A entrega é "pelo menos uma vez": se o relay
cair depois de publicar e antes de marcar, o evento é publicado de novo.
"""
import json
import os
import time

from comum.infra import cfg, esperar_dependencias, log, pg, rds

BANCO = "pedidos_db"
STREAM = "eventos:pedidos"
SERVICO = "relay"
INTERVALO = float(os.getenv("RELAY_INTERVALO", "0.5"))


def main() -> None:
    esperar_dependencias(BANCO)
    r = rds()
    log(SERVICO, f"pronto (polling a cada {INTERVALO}s)")
    while True:
        if cfg(r, "outbox:modo", "ingenuo") != "outbox":
            time.sleep(INTERVALO)
            continue
        try:
            publicar_pendentes(r)
        except Exception as erro:  # noqa: BLE001 - tabela ainda não existe, banco reiniciando...
            log(SERVICO, f"erro: {erro}", "amarelo")
        time.sleep(INTERVALO)


def publicar_pendentes(r) -> None:
    with pg(BANCO) as conn:
        linhas = conn.execute("""
            SELECT id, payload FROM outbox
             WHERE publicado_em IS NULL
             ORDER BY criado_em, id
             LIMIT 50
               FOR UPDATE SKIP LOCKED""").fetchall()
        for event_id, payload in linhas:
            r.xadd(STREAM, {"event_id": str(event_id), "dados": json.dumps(payload)})
            log(SERVICO, f"evento {str(event_id)[:8]} publicado no broker")

            # Injeção de falha para a demo: cai DEPOIS de publicar e ANTES de marcar.
            if r.decr("cfg:relay:falhar_apos") == 0:
                log(SERVICO, "💥 relay caiu depois de publicar e antes de marcar", "vermelho")
                os._exit(1)

            conn.execute("UPDATE outbox SET publicado_em = now() WHERE id = %s", (event_id,))
    # COMMIT das marcações acontece aqui. Se o processo cair antes, nada foi marcado.


if __name__ == "__main__":
    main()
