"""Demo do Leader Election: 3 agendadores cobrando faturas.

1. ANTES: sem eleição -> as 3 réplicas cobram a mesma fatura.
2. DEPOIS: lease no Redis -> só o líder cobra; derrubamos o líder e medimos o failover.
3. Líder antigo após pausa longa (GC), SEM fencing token -> cobrança duplicada.
4. Mesmo cenário COM fencing token -> o storage recusa o líder antigo.
"""
import json
import time

from comum.infra import pg, rds
from demo.comum_demo import COBRANCA_URL, esperar_estabilizar, esperar_http, passo, resultado, titulo

N_FATURAS = 5
PAUSA_SEG = 12
FORA_SEG = 20
r = rds()


def resetar(modo: str, fencing: bool) -> None:
    r.set("cfg:leader:modo", "sem_eleicao")    # todos viram seguidores
    time.sleep(0.5)
    r.delete("lider", "lider:token")
    with pg("cobranca_db") as conn:
        conn.execute("TRUNCATE faturas, cobrancas, recusas RESTART IDENTITY")
        conn.execute("UPDATE fencing SET ultimo = 0")
    r.set("cfg:leader:fencing", "1" if fencing else "0")
    r.set("cfg:leader:modo", modo)


def criar_faturas(n: int = N_FATURAS) -> None:
    # Insere logo depois de um "tick" dos agendadores, para todos lerem as
    # faturas no mesmo próximo ciclo (evita corrida com a própria demo).
    ciclo = 2.0
    time.sleep((ciclo - time.time() % ciclo + 0.3) % ciclo)
    with pg("cobranca_db") as conn:
        for i in range(n):
            conn.execute("INSERT INTO faturas (cliente) VALUES (%s)", (f"cliente-{i + 1:02d}",))


def medir() -> dict:
    with pg("cobranca_db") as conn:
        faturas = conn.execute("SELECT count(*) FROM faturas").fetchone()[0]
        cobrancas = conn.execute("SELECT count(*) FROM cobrancas").fetchone()[0]
        duplicadas = conn.execute("""
            SELECT coalesce(sum(n - 1), 0) FROM
              (SELECT count(*) AS n FROM cobrancas GROUP BY fatura_id) t""").fetchone()[0]
        recusas = conn.execute("SELECT count(*) FROM recusas").fetchone()[0]
        por_no = dict(conn.execute("SELECT no, count(*) FROM cobrancas GROUP BY no ORDER BY no").fetchall())
    return {"faturas": faturas, "cobrancas": cobrancas, "duplicadas": int(duplicadas),
            "recusas": recusas, "por_no": por_no}


def esperar_lider(diferente_de: str | None = None, maximo: float = 30) -> tuple[str, float]:
    inicio = time.time()
    while time.time() - inicio < maximo:
        lider = r.get("lider")
        if lider and lider != diferente_de:
            return lider, time.time() - inicio
        time.sleep(0.1)
    raise SystemExit("nenhum líder eleito")


def mostrar(m: dict, extra: list | None = None) -> None:
    linhas = [
        ("faturas", m["faturas"], None),
        ("cobranças feitas", m["cobrancas"], m["cobrancas"] == m["faturas"]),
        ("cobranças DUPLICADAS", m["duplicadas"], m["duplicadas"] == 0),
        ("cobranças por nó", m["por_no"], None),
    ]
    resultado(linhas + (extra or []))


def estabilizar() -> dict:
    esperar_estabilizar(lambda: json.dumps(medir(), sort_keys=True), minimo=4)
    return medir()


def cenario_antes() -> dict:
    titulo("1. ANTES — sem eleição: as 3 réplicas rodam o job")
    resetar("sem_eleicao", fencing=False)
    passo(f"criando {N_FATURAS} faturas pendentes")
    criar_faturas()
    m = estabilizar()
    mostrar(m)
    return m


def cenario_depois() -> dict:
    titulo("2. DEPOIS — eleição de líder com lease no Redis")
    resetar("lease", fencing=False)
    lider, _ = esperar_lider()
    passo(f"líder eleito: {lider} (token {r.get('lider:token')})")
    passo(f"criando {N_FATURAS} faturas pendentes")
    criar_faturas()
    m1 = estabilizar()
    mostrar(m1)

    passo(f"derrubando o líder {lider} (fica {FORA_SEG}s fora do ar)...")
    r.set(f"sim:queda:{lider}", FORA_SEG)
    t0 = time.time()
    while r.get(f"sim:queda:{lider}"):          # o nó consome o gatilho ao cair
        time.sleep(0.05)
    novo, _ = esperar_lider(diferente_de=lider)
    sem_lider = time.time() - t0
    passo(f"novo líder: {novo} (token {r.get('lider:token')}) depois de {sem_lider:.1f}s sem líder")
    passo(f"criando mais {N_FATURAS} faturas")
    criar_faturas()
    m2 = estabilizar()
    mostrar(m2, [("tempo sem líder (failover)", f"{sem_lider:.1f} s", None)])
    return {"antes_da_queda": m1, "depois_da_queda": m2, "lider": lider, "novo_lider": novo,
            "segundos_sem_lider": round(sem_lider, 1)}


def cenario_pausa(fencing: bool) -> dict:
    nome = "4. COM fencing token" if fencing else "3. SEM fencing token"
    titulo(f"{nome} — o líder trava (pausa de GC) no meio do job")
    resetar("lease", fencing=fencing)
    lider, _ = esperar_lider()
    passo(f"líder: {lider} (token {r.get('lider:token')}); ele vai pausar {PAUSA_SEG}s depois de ler as faturas")
    r.set(f"sim:pausa:{lider}", PAUSA_SEG)
    criar_faturas()
    novo, _ = esperar_lider(diferente_de=lider)
    passo(f"durante a pausa, o lease expirou e {novo} virou líder (token {r.get('lider:token')})")
    passo(f"esperando {lider} acordar e tentar cobrar com o token antigo...")
    time.sleep(PAUSA_SEG)
    m = estabilizar()
    mostrar(m, [("escritas recusadas pelo fencing", m["recusas"], None)])
    return m


def main() -> None:
    esperar_http(COBRANCA_URL)
    resultados = {
        "antes": cenario_antes(),
        "depois": cenario_depois(),
        "pausa_sem_fencing": cenario_pausa(fencing=False),
        "pausa_com_fencing": cenario_pausa(fencing=True),
    }
    with open("resultados/leader.json", "w") as f:
        json.dump(resultados, f, indent=2)
    titulo("Resumo salvo em resultados/leader.json")


if __name__ == "__main__":
    main()
