"""Agendador de cobranças (rodam 3 réplicas: A, B e C).

A cada ciclo, o job lê as faturas pendentes e cobra cada uma.

cfg:leader:modo = "sem_eleicao": todas as réplicas rodam o job (cobrança repetida).
cfg:leader:modo = "lease": só o líder roda. O líder é quem consegue gravar a chave
"lider" no Redis (SET NX PX = lease com prazo) e precisa renová-la antes de expirar.
Cada vez que alguém vira líder, ganha um FENCING TOKEN novo (INCR, sempre crescente).
"""
import os
import time

import requests

from comum.infra import cfg, esperar_dependencias, log, rds

NO = os.getenv("NO", "A")
SERVICO = f"agendador-{NO}"
COBRANCA_URL = os.getenv("COBRANCA_URL", "http://localhost:8002")
CICLO = float(os.getenv("CICLO_SEG", "2"))          # intervalo entre execuções do job
TTL_MS = int(os.getenv("LEASE_TTL_MS", "6000"))     # validade do lease
RENOVA = TTL_MS / 1000 / 3                          # renova a cada ~1/3 do TTL
PROCESSAMENTO = 0.5                                 # tempo entre ler e cobrar (lote)

# Renova o lease só se ele ainda for meu (atômico no Redis).
RENOVAR_LUA = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
  return redis.call('PEXPIRE', KEYS[1], ARGV[2])
end
return 0
"""


class Agendador:
    def __init__(self) -> None:
        self.r = rds()
        self.renovar = self.r.register_script(RENOVAR_LUA)
        self.lider = False
        self.token: int | None = None
        self.proxima_renovacao = 0.0
        self.proximo_job = self.alinhar(time.time())

    @staticmethod
    def alinhar(t: float) -> float:
        """Próximo múltiplo do ciclo (todas as réplicas disparam juntas)."""
        return (int(t // CICLO) + 1) * CICLO

    # ---------------- eleição ----------------
    def tentar_virar_lider(self) -> None:
        if self.r.set("lider", NO, nx=True, px=TTL_MS):
            self.lider = True
            self.token = self.r.incr("lider:token")
            self.proxima_renovacao = time.time() + RENOVA
            log(SERVICO, f"👑 virei LÍDER (fencing token {self.token})", "verde")

    def renovar_lease(self) -> None:
        if time.time() < self.proxima_renovacao:
            return
        if self.renovar(keys=["lider"], args=[NO, TTL_MS]):
            self.proxima_renovacao = time.time() + RENOVA
        else:
            self.deixar_de_ser_lider("lease expirou / outro nó assumiu")

    def deixar_de_ser_lider(self, motivo: str) -> None:
        if self.lider:
            log(SERVICO, f"deixei de ser líder: {motivo}", "amarelo")
        self.lider = False
        self.token = None

    # ---------------- job ----------------
    def executar_job(self) -> None:
        pendentes = requests.get(f"{COBRANCA_URL}/faturas/pendentes", timeout=5).json()
        if not pendentes:
            return
        log(SERVICO, f"job: {len(pendentes)} fatura(s) pendente(s), cobrando com token {self.token}")
        time.sleep(PROCESSAMENTO)

        # Injeção de falha para a demo: pausa longa (como um GC stop-the-world).
        pausa = self.r.getdel(f"sim:pausa:{NO}")
        if pausa:
            log(SERVICO, f"⏸  pausa longa de {pausa}s (simulando GC) — não renovo o lease", "amarelo")
            time.sleep(float(pausa))
            log(SERVICO, "▶  voltei da pausa e continuo achando que sou líder", "amarelo")

        for f in pendentes:
            resp = requests.post(f"{COBRANCA_URL}/cobrancas",
                                 json={"fatura_id": f["id"], "no": NO, "token": self.token}, timeout=5)
            if resp.status_code == 409:
                dados = resp.json()
                log(SERVICO, f"⛔ cobrança recusada: meu token {dados['token']} < {dados['ultimo']}", "vermelho")
                self.deixar_de_ser_lider("fencing token antigo")
                return
            log(SERVICO, f"cobrei a fatura {f['id']} ({f['cliente']})")

    # ---------------- laço principal ----------------
    def rodar(self) -> None:
        if self.r.exists(f"sim:fora:{NO}"):
            log(SERVICO, "reiniciando... (máquina ainda fora do ar)", "cinza")
            while self.r.exists(f"sim:fora:{NO}"):
                time.sleep(0.5)
        log(SERVICO, f"pronto (ciclo {CICLO}s, lease {TTL_MS} ms)")
        while True:
            fora = self.r.getdel(f"sim:queda:{NO}")
            if fora:
                # Simula a máquina fora do ar por alguns segundos (o reinício automático
                # do orquestrador só "volta" de verdade quando esse prazo acabar).
                self.r.set(f"sim:fora:{NO}", "1", ex=int(fora))
                log(SERVICO, f"💥 processo caiu (fora do ar por {fora}s)", "vermelho")
                os._exit(1)

            modo = cfg(self.r, "leader:modo", "sem_eleicao")
            if modo == "lease":
                if self.lider:
                    self.renovar_lease()
                else:
                    self.tentar_virar_lider()
            else:
                self.deixar_de_ser_lider("modo sem eleição")

            agora = time.time()
            if agora >= self.proximo_job:
                self.proximo_job = self.alinhar(agora)
                if modo == "sem_eleicao" or self.lider:
                    try:
                        self.executar_job()
                    except requests.RequestException as erro:
                        log(SERVICO, f"erro chamando cobrança: {erro}", "amarelo")
            time.sleep(0.1)


if __name__ == "__main__":
    esperar_dependencias()
    Agendador().rodar()
