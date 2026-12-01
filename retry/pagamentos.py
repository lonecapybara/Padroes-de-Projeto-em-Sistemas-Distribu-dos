import json
import os
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from time import sleep


BANCO = Path(os.environ.get("PAGAMENTOS_DB", Path(__file__).with_name("pagamentos.db")))
PAUSA_ETAPA = float(os.environ.get("PAUSA_ETAPA", "2"))
TRAVA = Lock()
CENARIOS = {"temporario", "resposta-perdida", "persistente", "normal"}


def conectar():
    banco = sqlite3.connect(BANCO, timeout=5)
    banco.execute("PRAGMA foreign_keys = ON")
    return banco


def preparar_banco():
    banco = conectar()
    try:
        with banco:
            banco.execute("""CREATE TABLE IF NOT EXISTS pagamentos (
                pedido TEXT PRIMARY KEY,
                valor_centavos INTEGER NOT NULL CHECK(valor_centavos > 0),
                cenario TEXT NOT NULL
            )""")
            banco.execute("""CREATE TABLE IF NOT EXISTS reservas (
                pedido TEXT PRIMARY KEY REFERENCES pagamentos(pedido),
                descricao TEXT NOT NULL
            )""")
            banco.execute("""CREATE TABLE IF NOT EXISTS lancamentos (
                pedido TEXT PRIMARY KEY REFERENCES pagamentos(pedido),
                valor_centavos INTEGER NOT NULL CHECK(valor_centavos > 0)
            )""")
            banco.execute("""CREATE TABLE IF NOT EXISTS confirmacoes (
                pedido TEXT PRIMARY KEY REFERENCES pagamentos(pedido),
                status TEXT NOT NULL
            )""")
    finally:
        banco.close()


def mostrar_etapa(mensagem):
    print(mensagem, flush=True)
    sleep(PAUSA_ETAPA)


def mostrar_rollback(banco, pedido):
    # O banco desfaz tudo junto. As mensagens verificam o resultado de cada etapa.
    banco.rollback()
    mostrar_etapa("\nROLLBACK EXECUTADO.")
    print("Verificando as etapas anteriores...", flush=True)
    etapas = [(3, "lancamentos", "Lançamento"), (2, "reservas", "Reserva"),
              (1, "pagamentos", "Pagamento")]
    for numero, tabela, descricao in etapas:
        quantidade = banco.execute(
            f"SELECT COUNT(*) FROM {tabela} WHERE pedido = ?", (pedido,)
        ).fetchone()[0]
        estado = "DESFEITA - nenhum registro permaneceu" if quantidade == 0 else "ATENÇÃO - registro encontrado"
        mostrar_etapa(f"  ETAPA {numero} ({descricao}): {estado}.")
    tabelas = ("pagamentos", "reservas", "lancamentos", "confirmacoes")
    registros = [banco.execute(
        f"SELECT COUNT(*) FROM {tabela} WHERE pedido = ?", (pedido,)
    ).fetchone()[0] for tabela in tabelas]
    print(f"\nRegistros nas etapas 1 / 2 / 3 / 4: {registros}", flush=True)
    return registros


class Pagamentos(BaseHTTPRequestHandler):
    def log_message(self, formato, *args):
        pass

    def responder(self, status, dados):
        corpo = json.dumps(dados, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    def do_POST(self):
        prefixo = "/cobrancas/"
        if not self.path.startswith(prefixo):
            self.responder(404, {"erro": "Rota inválida"})
            return
        pedido = self.path.removeprefix(prefixo)
        try:
            dados = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            if not isinstance(dados, dict):
                raise ValueError()
            valor = dados["valor_centavos"]
            cenario = dados["cenario"]
            usar_retry = dados.get("usar_retry", False)
            if (not pedido or type(valor) is not int or valor <= 0
                    or not isinstance(cenario, str) or cenario not in CENARIOS
                    or type(usar_retry) is not bool):
                raise ValueError()
        except (ValueError, KeyError, TypeError):
            self.responder(400, {"erro": "Pedido, valor, cenário ou usar_retry inválido"})
            return
        with TRAVA:
            self.processar(pedido, valor, cenario, usar_retry)

    def processar(self, pedido, valor, cenario, usar_retry):
        banco = conectar()
        historico = []
        limite = 4 if usar_retry else 1
        try:
            banco.execute("BEGIN IMMEDIATE")
            existente = banco.execute(
                "SELECT valor_centavos, cenario FROM pagamentos WHERE pedido = ?", (pedido,)
            ).fetchone()
            if existente:
                banco.rollback()
                if existente != (valor, cenario):
                    self.responder(409, {"erro": "Mesma chave com dados diferentes"})
                    return
                mostrar_etapa("\nIDEMPOTÊNCIA: pagamento já confirmado. Resultado anterior recuperado.")
                self.responder(200, {"pagamento": "aprovado", "reutilizado": True,
                                     "tentativas": 0, "historico": []})
                return

            print("\n" + "=" * 72, flush=True)
            print(f"PEDIDO: {pedido[:8]} | RETRY: {'ATIVADO' if usar_retry else 'DESATIVADO'}", flush=True)
            mostrar_etapa("\nINÍCIO DA TRANSAÇÃO. Alterações aguardam COMMIT.")
            banco.execute("INSERT INTO pagamentos VALUES (?, ?, ?)", (pedido, valor, cenario))
            mostrar_etapa("\nETAPA 1/4 - Registrar pagamento: OK, aguardando commit.")
            banco.execute("INSERT INTO reservas VALUES (?, ?)", (pedido, "Reserva fictícia"))
            mostrar_etapa("\nETAPA 2/4 - Registrar reserva: OK, aguardando commit.")
            banco.execute("INSERT INTO lancamentos VALUES (?, ?)", (pedido, valor))
            mostrar_etapa("\nETAPA 3/4 - Registrar lançamento: OK, aguardando commit.")

            for tentativa in range(1, limite + 1):
                mostrar_etapa(f"\nETAPA 4/4 - Confirmar operação. Tentativa {tentativa} de {limite}.")
                falhou = cenario == "persistente" or (cenario == "temporario" and tentativa <= 3)
                if not falhou:
                    banco.execute("INSERT INTO confirmacoes VALUES (?, ?)", (pedido, "confirmado"))
                    historico.append({"tentativa": tentativa, "resultado": "Etapa 4 concluída"})
                    mostrar_etapa("  ETAPA 4: OK")
                    banco.commit()
                    mostrar_etapa("\nCOMMIT EXECUTADO. As quatro etapas foram confirmadas juntas.")
                    print("RESULTADO: operação concluída.", flush=True)
                    if cenario == "resposta-perdida":
                        mostrar_etapa("\nSIMULAÇÃO: resposta perdida após o commit.")
                        self.close_connection = True
                        return
                    self.responder(200, {"pagamento": "aprovado", "reutilizado": False,
                                         "tentativas": tentativa, "historico": historico})
                    return

                mostrar_etapa("  ETAPA 4: FALHOU. Falha simulada na confirmação.")
                evento = {"tentativa": tentativa, "resultado": "Falha simulada na etapa 4"}
                historico.append(evento)
                if tentativa < limite:
                    espera = 2 ** (tentativa - 1)
                    evento["espera_segundos"] = espera
                    print("\nEtapas 1, 2 e 3 continuam pendentes.", flush=True)
                    print("O Retry repetirá SOMENTE a etapa 4.", flush=True)
                    for restante in range(espera, 0, -1):
                        print(f"  Nova tentativa em {restante} s...", flush=True)
                        sleep(1)

            mostrar_etapa("\nLIMITE DE TENTATIVAS ATINGIDO." if usar_retry else "\nRETRY DESATIVADO.")
            registros = mostrar_rollback(banco, pedido)
            print("\nRESULTADO: operação cancelada após rollback.", flush=True)
            self.responder(503, {"erro": "Etapa 4 falhou; transação desfeita", "tentativas": limite,
                                 "historico": historico, "registros_apos_rollback": registros})
        except sqlite3.Error as erro:
            banco.rollback()
            print(f"\nERRO NO BANCO: {erro}. ROLLBACK executado.", flush=True)
            self.responder(500, {"erro": "Erro no banco; transação desfeita",
                                 "tentativas": len(historico), "historico": historico})
        finally:
            banco.close()

    def do_GET(self):
        prefixo = "/pagamentos/"
        if not self.path.startswith(prefixo):
            self.responder(404, {"erro": "Rota inválida"})
            return
        pedido = self.path.removeprefix(prefixo)
        banco = conectar()
        try:
            registros = {tabela: banco.execute(
                f"SELECT COUNT(*) FROM {tabela} WHERE pedido = ?", (pedido,)
            ).fetchone()[0] for tabela in ("pagamentos", "reservas", "lancamentos", "confirmacoes")}
            total = banco.execute(
                "SELECT COALESCE(SUM(valor_centavos), 0) FROM lancamentos WHERE pedido = ?", (pedido,)
            ).fetchone()[0]
        finally:
            banco.close()
        self.responder(200, {"pedido": pedido, **registros, "total_centavos": total})


if __name__ == "__main__":
    preparar_banco()
    print(f"PAGAMENTOS em http://127.0.0.1:8001 | pausa por etapa: {PAUSA_ETAPA} s", flush=True)
    servidor = ThreadingHTTPServer(("127.0.0.1", 8001), Pagamentos)
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        print("\nServiço encerrado.", flush=True)
    finally:
        servidor.server_close()
