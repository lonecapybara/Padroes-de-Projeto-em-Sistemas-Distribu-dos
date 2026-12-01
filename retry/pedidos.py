import json
from http.client import RemoteDisconnected
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4


URL_PAGAMENTOS = "http://127.0.0.1:8001"
TEMPO_LIMITE = 120
CENARIOS = {"temporario", "resposta-perdida", "persistente", "normal"}
FALHAS_COMUNICACAO = (URLError, TimeoutError, RemoteDisconnected, ConnectionError)


def consultar_pagamento(pedido, valor):
    print("\nA resposta não chegou. Consultando o banco de pagamentos...", flush=True)
    try:
        with urlopen(f"{URL_PAGAMENTOS}/pagamentos/{pedido}", timeout=10) as resposta:
            registros = json.load(resposta)
        etapas = ("pagamentos", "reservas", "lancamentos", "confirmacoes")
        confirmado = (all(registros.get(etapa) == 1 for etapa in etapas)
                      and registros.get("total_centavos") == valor)
        if confirmado:
            print("Consulta concluída: quatro etapas confirmadas e uma cobrança registrada.", flush=True)
            return 200, {"pagamento": "aprovado", "reutilizado": True,
                         "recuperado_por_consulta": True, "tentativas": None,
                         "historico": [{"tentativa": None, "resultado":
                                        "Resposta perdida; pagamento confirmado por consulta"}]}
    except (*FALHAS_COMUNICACAO, ValueError, TypeError, AttributeError):
        print("Não foi possível confirmar o resultado pela consulta.", flush=True)
    return 502, {"erro": "Resultado desconhecido por falha de comunicação",
                 "status_pedido": "pendente de confirmação", "tentativas": None, "historico": []}


def solicitar_pagamento(pedido, dados, usar_retry):
    corpo = json.dumps({**dados, "usar_retry": usar_retry}).encode("utf-8")
    requisicao = Request(f"{URL_PAGAMENTOS}/cobrancas/{pedido}", data=corpo,
                         headers={"Content-Type": "application/json"}, method="POST")
    try:
        try:
            resposta = urlopen(requisicao, timeout=TEMPO_LIMITE)
        except HTTPError as erro:
            resposta = erro
        with resposta:
            return resposta.code, json.load(resposta)
    except FALHAS_COMUNICACAO:
        return consultar_pagamento(pedido, dados["valor_centavos"])
    except (ValueError, TypeError):
        return 502, {"erro": "Resposta inválida recebida de pagamentos",
                     "status_pedido": "pendente de confirmação", "tentativas": None, "historico": []}


class Pedidos(BaseHTTPRequestHandler):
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
        modos = {"/pedidos/sem-retry": False, "/pedidos/com-retry": True}
        if self.path not in modos:
            self.responder(404, {"erro": "Rota inválida"})
            return
        try:
            tamanho = int(self.headers.get("Content-Length", 0))
            dados = json.loads(self.rfile.read(tamanho)) if tamanho else {}
            if not isinstance(dados, dict):
                raise ValueError()
            cenario = dados.get("cenario", "temporario")
            valor = dados.get("valor_centavos", 10000)
            if (not isinstance(cenario, str) or cenario not in CENARIOS
                    or type(valor) is not int or valor <= 0):
                raise ValueError()
        except (ValueError, TypeError):
            self.responder(400, {"erro": "Valor ou cenário inválido"})
            return

        pedido = uuid4().hex
        usar_retry = modos[self.path]
        inicio = monotonic()
        print(f"\nNOVO PEDIDO {pedido[:8]} | Retry da etapa 4: {usar_retry}", flush=True)
        print("Solicitação enviada. Acompanhe pagamentos.py.", flush=True)
        status, resultado = solicitar_pagamento(
            pedido, {"valor_centavos": valor, "cenario": cenario}, usar_retry
        )
        tempo = round(monotonic() - inicio, 3)
        print(f"Resposta final: HTTP {status} | tempo total: {tempo:.3f} s", flush=True)
        self.responder(status, {**resultado, "pedido": pedido, "cenario": cenario,
                                "usar_retry": usar_retry, "tempo_segundos": tempo})


if __name__ == "__main__":
    print("PEDIDOS em http://127.0.0.1:8000", flush=True)
    servidor = ThreadingHTTPServer(("127.0.0.1", 8000), Pedidos)
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        print("\nServiço encerrado.", flush=True)
    finally:
        servidor.server_close()
