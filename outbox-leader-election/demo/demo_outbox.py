"""Demo do Transactional Outbox: antes (escrita dupla) x depois (outbox).

Em cada cenário: cria 20 pedidos; em 4 deles o serviço de pedidos cai logo
depois do COMMIT. Ao final, compara pedidos x eventos x reservas de estoque.
"""
import json
import time

import requests

from comum.infra import pg, rds
from demo.comum_demo import (PEDIDOS_URL, esperar_estabilizar, esperar_http, passo,
                             resultado, titulo)

N_PEDIDOS = 20
QUEDAS = {4, 9, 14, 19}           # pedidos em que o serviço cai após o COMMIT
STREAM = "eventos:pedidos"
r = rds()


def resetar(modo: str, idempotente: bool, relay_falha_apos: int | None) -> None:
    r.set("cfg:outbox:modo", "ingenuo")       # pausa o relay durante a limpeza
    time.sleep(1)
    with pg("pedidos_db") as conn:
        conn.execute("TRUNCATE pedidos, outbox")
    with pg("estoque_db") as conn:
        conn.execute("TRUNCATE reservas, eventos_processados")
    r.delete(STREAM)                          # o estoque recria o grupo sozinho
    r.set("cfg:estoque:idempotente", "1" if idempotente else "0")
    if relay_falha_apos:
        r.set("cfg:relay:falhar_apos", relay_falha_apos)
    else:
        r.delete("cfg:relay:falhar_apos")
    time.sleep(1.5)
    r.set("cfg:outbox:modo", modo)


def criar_pedidos() -> int:
    quedas = 0
    for i in range(1, N_PEDIDOS + 1):
        cair = i in QUEDAS
        try:
            requests.post(f"{PEDIDOS_URL}/pedidos", json={"item": f"produto-{i:02d}", "qtd": 1},
                          headers={"x-simular-queda": "1"} if cair else {}, timeout=5)
        except requests.RequestException:
            pass  # a conexão cai junto com o processo
        if cair:
            quedas += 1
            esperar_http(PEDIDOS_URL)          # o orquestrador reinicia o serviço
    return quedas


def medir() -> dict:
    with pg("pedidos_db") as conn:
        pedidos = {str(x[0]) for x in conn.execute("SELECT id FROM pedidos").fetchall()}
        pendentes = conn.execute("SELECT count(*) FROM outbox WHERE publicado_em IS NULL").fetchone()[0]
    with pg("estoque_db") as conn:
        reservas = conn.execute("SELECT pedido_id FROM reservas").fetchall()
        processados = conn.execute("SELECT count(*) FROM eventos_processados").fetchone()[0]
    pedidos_reservados = [str(x[0]) for x in reservas]
    return {
        "pedidos": len(pedidos),
        "eventos_no_broker": r.xlen(STREAM) if r.exists(STREAM) else 0,
        "outbox_pendentes": pendentes,
        "reservas": len(pedidos_reservados),
        "sem_reserva": len(pedidos - set(pedidos_reservados)),
        "reservas_duplicadas": len(pedidos_reservados) - len(set(pedidos_reservados)),
        "processados": processados,
    }


def cenario(nome: str, modo: str, idempotente: bool, relay_falha_apos: int | None = None) -> dict:
    titulo(nome)
    resetar(modo, idempotente, relay_falha_apos)
    passo(f"criando {N_PEDIDOS} pedidos; o serviço cai logo após o COMMIT nos pedidos {sorted(QUEDAS)}")
    if relay_falha_apos:
        passo(f"o relay também vai cair depois de publicar o {relay_falha_apos}º evento, antes de marcá-lo")
    inicio = time.time()
    quedas = criar_pedidos()
    passo("esperando o relay e o estoque terminarem...")
    esperar_estabilizar(lambda: json.dumps(medir(), sort_keys=True))
    m = medir()
    m["quedas"] = quedas
    m["duracao_s"] = round(time.time() - inicio, 1)
    linhas = [
        ("pedidos gravados", m["pedidos"], None),
        ("quedas do serviço de pedidos", quedas, None),
        ("eventos entregues pelo broker", m["eventos_no_broker"], None),
        ("reservas de estoque", m["reservas"], m["reservas"] == m["pedidos"] and not m["reservas_duplicadas"]),
        ("pedidos SEM reserva (evento perdido)", m["sem_reserva"], m["sem_reserva"] == 0),
        ("reservas duplicadas", m["reservas_duplicadas"], m["reservas_duplicadas"] == 0),
    ]
    if idempotente:
        linhas.append(("eventos repetidos ignorados", m["eventos_no_broker"] - m["processados"], None))
    resultado(linhas)
    return m


def main() -> None:
    esperar_http(PEDIDOS_URL)
    resultados = {
        "antes": cenario("ANTES — escrita dupla (grava no banco e depois publica no broker)",
                         modo="ingenuo", idempotente=False),
        "depois": cenario("DEPOIS — Transactional Outbox + consumidor idempotente",
                          modo="outbox", idempotente=True, relay_falha_apos=3),
        "sem_idempotencia": cenario("EXTRA — Outbox com consumidor NÃO idempotente (por que Idempotency importa)",
                                    modo="outbox", idempotente=False, relay_falha_apos=3),
    }
    with open("resultados/outbox.json", "w") as f:
        json.dump(resultados, f, indent=2)
    titulo("Resumo salvo em resultados/outbox.json")


if __name__ == "__main__":
    main()
