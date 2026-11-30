"""Conexões e utilitários compartilhados por todos os serviços."""
import os
import sys
import time
from datetime import datetime

import psycopg
import redis

PG_HOST = os.getenv("PG_HOST", "localhost")
PG_PORT = int(os.getenv("PG_PORT", "5432"))
PG_USER = os.getenv("PG_USER", "postgres")
PG_PASSWORD = os.getenv("PG_PASSWORD", "postgres")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

# Cores ANSI só para deixar os logs mais legíveis na apresentação.
CORES = {"verde": "\033[32m", "vermelho": "\033[31m", "amarelo": "\033[33m",
         "azul": "\033[36m", "cinza": "\033[90m", "fim": "\033[0m"}


def pg(banco: str) -> psycopg.Connection:
    """Abre uma conexão com o banco de um serviço (cada serviço tem o seu)."""
    return psycopg.connect(host=PG_HOST, port=PG_PORT, user=PG_USER,
                           password=PG_PASSWORD, dbname=banco)


def rds() -> redis.Redis:
    return redis.Redis.from_url(REDIS_URL, decode_responses=True)


def log(servico: str, msg: str, cor: str | None = None) -> None:
    agora = datetime.now().strftime("%H:%M:%S.%f")[:-3]
    texto = f"{agora} [{servico:<11}] {msg}"
    if cor:
        texto = f"{CORES[cor]}{texto}{CORES['fim']}"
    print(texto, flush=True)


def esperar_dependencias(banco: str | None = None, tentativas: int = 60) -> None:
    """Espera Postgres e Redis subirem (útil no docker compose)."""
    for _ in range(tentativas):
        try:
            rds().ping()
            if banco:
                with pg(banco) as conn:
                    conn.execute("SELECT 1")
            return
        except Exception:  # noqa: BLE001 - qualquer falha de conexão: tenta de novo
            time.sleep(1)
    sys.exit(f"dependências indisponíveis ({banco})")


def cfg(r: redis.Redis, chave: str, padrao: str) -> str:
    """Lê uma configuração de demonstração guardada no Redis (muda sem reiniciar)."""
    valor = r.get(f"cfg:{chave}")
    return valor if valor is not None else padrao
