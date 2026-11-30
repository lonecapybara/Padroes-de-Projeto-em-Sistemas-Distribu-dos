"""Sobe todos os serviços como processos locais (alternativa ao Docker).

Requer Postgres (com pedidos_db, estoque_db e cobranca_db) e Redis rodando.
Reinicia automaticamente qualquer processo que "cair" durante as demos,
como o `restart: always` do docker compose.
"""
import subprocess
import sys
import time

PY = sys.executable
SERVICOS = {
    "pedidos": [PY, "-m", "uvicorn", "outbox.pedidos:app", "--port", "8001", "--log-level", "warning"],
    "relay": [PY, "-m", "outbox.relay"],
    "estoque": [PY, "-m", "outbox.estoque"],
    "cobranca": [PY, "-m", "uvicorn", "leader.cobranca:app", "--port", "8002", "--log-level", "warning"],
    "agendador-A": [PY, "-m", "leader.agendador"],
    "agendador-B": [PY, "-m", "leader.agendador"],
    "agendador-C": [PY, "-m", "leader.agendador"],
}


def iniciar(nome: str) -> subprocess.Popen:
    import os
    env = dict(os.environ)
    if nome.startswith("agendador-"):
        env["NO"] = nome[-1]
    return subprocess.Popen(SERVICOS[nome], env=env)


def main() -> None:
    procs = {nome: iniciar(nome) for nome in SERVICOS}
    try:
        while True:
            for nome, p in procs.items():
                if p.poll() is not None:
                    print(f"[supervisor] {nome} saiu (código {p.returncode}); reiniciando em 1s", flush=True)
                    time.sleep(1)
                    procs[nome] = iniciar(nome)
            time.sleep(0.3)
    except KeyboardInterrupt:
        for p in procs.values():
            p.terminate()


if __name__ == "__main__":
    main()
