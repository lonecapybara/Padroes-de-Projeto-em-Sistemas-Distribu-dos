"""Serviço de Cobrança (o recurso compartilhado que os agendadores usam).

Guarda as faturas e as cobranças. Com cfg:leader:fencing = 1, aplica o
FENCING TOKEN: recusa escritas com token menor que o maior já visto.
"""
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from comum.infra import cfg, esperar_dependencias, log, pg, rds

BANCO = "cobranca_db"
SERVICO = "cobranca"

app = FastAPI(title="Serviço de Cobrança")
r = rds()


class NovaCobranca(BaseModel):
    fatura_id: int
    no: str
    token: int | None = None


@app.on_event("startup")
def criar_tabelas() -> None:
    esperar_dependencias(BANCO)
    with pg(BANCO) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS faturas (
                id SERIAL PRIMARY KEY,
                cliente TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pendente')""")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS cobrancas (
                id SERIAL PRIMARY KEY,
                fatura_id INT NOT NULL,
                no TEXT NOT NULL,
                token BIGINT,
                criado_em TIMESTAMPTZ NOT NULL DEFAULT now())""")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS recusas (
                id SERIAL PRIMARY KEY,
                fatura_id INT NOT NULL,
                no TEXT NOT NULL,
                token BIGINT,
                ultimo_token BIGINT,
                criado_em TIMESTAMPTZ NOT NULL DEFAULT now())""")
        conn.execute("CREATE TABLE IF NOT EXISTS fencing (id INT PRIMARY KEY, ultimo BIGINT NOT NULL)")
        conn.execute("INSERT INTO fencing VALUES (1, 0) ON CONFLICT DO NOTHING")
    log(SERVICO, "pronto")


@app.get("/saude")
def saude() -> dict:
    return {"ok": True}


@app.get("/faturas/pendentes")
def pendentes() -> list[dict]:
    with pg(BANCO) as conn:
        linhas = conn.execute(
            "SELECT id, cliente FROM faturas WHERE status = 'pendente' ORDER BY id").fetchall()
    return [{"id": i, "cliente": c} for i, c in linhas]


@app.post("/cobrancas", status_code=201)
def cobrar(c: NovaCobranca):
    usar_fencing = cfg(r, "leader:fencing", "0") == "1"
    with pg(BANCO) as conn:
        if usar_fencing and c.token is not None:
            # Atômico: só aceita se o token for >= ao maior já visto.
            ok = conn.execute(
                "UPDATE fencing SET ultimo = %s WHERE id = 1 AND ultimo <= %s RETURNING ultimo",
                (c.token, c.token)).fetchone()
            if not ok:
                ultimo = conn.execute("SELECT ultimo FROM fencing WHERE id = 1").fetchone()[0]
                conn.execute(
                    "INSERT INTO recusas (fatura_id, no, token, ultimo_token) VALUES (%s, %s, %s, %s)",
                    (c.fatura_id, c.no, c.token, ultimo))
                log(SERVICO, f"⛔ RECUSADO: nó {c.no} com token {c.token} < último {ultimo}", "vermelho")
                return JSONResponse(status_code=409,
                                    content={"recusado": True, "token": c.token, "ultimo": ultimo})
        conn.execute("INSERT INTO cobrancas (fatura_id, no, token) VALUES (%s, %s, %s)",
                     (c.fatura_id, c.no, c.token))
        conn.execute("UPDATE faturas SET status = 'paga' WHERE id = %s", (c.fatura_id,))
    log(SERVICO, f"cobrança da fatura {c.fatura_id} feita pelo nó {c.no} (token {c.token})")
    return {"ok": True}
