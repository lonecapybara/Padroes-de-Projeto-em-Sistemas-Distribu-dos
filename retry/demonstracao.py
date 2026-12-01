import argparse
import json
from http.client import RemoteDisconnected
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def chamar(url, dados=None):
    corpo = json.dumps(dados).encode("utf-8") if dados is not None else None
    requisicao = Request(url, data=corpo, headers={"Content-Type": "application/json"})
    try:
        resposta = urlopen(requisicao, timeout=240)
    except HTTPError as erro:
        resposta = erro
    with resposta:
        return resposta.code, json.load(resposta)


def mostrar_historico(resultado):
    print("\nHISTÓRICO RECEBIDO DO SERVIÇO DE PAGAMENTOS")
    historico = resultado.get("historico", [])
    if not historico:
        print("  Nenhuma tentativa da etapa 4 foi informada.")
    for evento in historico:
        tentativa = evento.get("tentativa")
        mensagem = evento.get("resultado", "")
        if tentativa is None:
            print(f"  {mensagem}")
        else:
            print(f"  Etapa 4 — tentativa {tentativa}: {mensagem}")
        if "espera_segundos" in evento:
            print(f"    Espera de {evento['espera_segundos']} s para repetir somente a etapa 4.")


def mostrar_banco(banco):
    etapas = [
        ("pagamentos", "Etapa 1 — Pagamento"),
        ("reservas", "Etapa 2 — Reserva"),
        ("lancamentos", "Etapa 3 — Lançamento"),
        ("confirmacoes", "Etapa 4 — Confirmação"),
    ]
    print("\nVERIFICAÇÃO DO BANCO DE DADOS")
    for chave, descricao in etapas:
        quantidade = banco[chave]
        estado = "SEM REGISTRO" if quantidade == 0 else f"{quantidade} REGISTRO(S)"
        print(f"  {descricao:<27} {estado}")
    print(f"\n  Valor registrado: R$ {banco['total_centavos'] / 100:.2f}")


def explicar_resultado(status, resultado, banco):
    etapas = ("pagamentos", "reservas", "lancamentos", "confirmacoes")
    tudo_confirmado = all(banco[etapa] == 1 for etapa in etapas)
    tudo_desfeito = all(banco[etapa] == 0 for etapa in etapas)

    if status == 200 and tudo_confirmado:
        print("\nRESULTADO: OPERAÇÃO CONFIRMADA")
        if resultado.get("recuperado_por_consulta"):
            print("  Resposta perdida após commit. Pagamento recuperado por consulta.")
        else:
            print("  Etapas 1, 2 e 3 executadas uma vez. Etapa 4 concluída.")
            print("  COMMIT confirmou as quatro etapas juntas.")
        print("  Uma única cobrança está registrada no banco.")
    elif status == 503 and "registros_apos_rollback" in resultado and tudo_desfeito:
        print("\nRESULTADO: OPERAÇÃO CANCELADA COM ROLLBACK")
        print("  Etapas 1, 2 e 3 foram executadas e ficaram pendentes. Etapa 4 falhou.")
        print("  Tentativas esgotadas." if resultado.get("usar_retry") else "  Retry desativado.")
        print("  ROLLBACK desfez as etapas anteriores.")
        print("  Etapa 3 — Lançamento desfeito: VERIFICADO")
        print("  Etapa 2 — Reserva desfeita: VERIFICADO")
        print("  Etapa 1 — Pagamento desfeito: VERIFICADO")
    else:
        print("\nRESULTADO: NECESSITA VERIFICAÇÃO")
        print(f"  {resultado.get('erro', 'Resultado inesperado.')} ")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--automatico", action="store_true", help="Executa sem pedir Enter")
    parser.add_argument("--todos", action="store_true", help="Inclui resposta perdida e falha persistente")
    args = parser.parse_args()
    print("\nRETRY SOMENTE NA ETAPA 4 + TRANSAÇÃO")
    print("=" * 78)
    print("1. Pagamento | 2. Reserva | 3. Lançamento | 4. Confirmação")
    print("Mostre o terminal de pagamentos.py para acompanhar as etapas pausadas.")

    testes = [("Sem Retry", "sem-retry", "temporario"), ("Com Retry", "com-retry", "temporario")]
    if args.todos:
        testes.extend([
            ("Resposta perdida", "com-retry", "resposta-perdida"),
            ("Tentativas esgotadas", "com-retry", "persistente"),
        ])

    resumo = []
    for titulo, modo, cenario in testes:
        print("\n" + "=" * 78)
        print(titulo.upper())
        if not args.automatico:
            input("\nPressione ENTER para iniciar este cenário...")
        print("\nEm execução. Acompanhe pagamentos.py.", flush=True)
        status, resultado = chamar(
            f"http://127.0.0.1:8000/pedidos/{modo}",
            {"cenario": cenario, "valor_centavos": 10000},
        )
        mostrar_historico(resultado)
        status_consulta, banco = chamar(f"http://127.0.0.1:8001/pagamentos/{resultado['pedido']}")
        if status_consulta != 200:
            print("\nNão foi possível verificar o banco.", banco)
            continue
        mostrar_banco(banco)
        explicar_resultado(status, resultado, banco)
        tentativas = resultado.get("tentativas")
        tentativas_texto = str(tentativas) if tentativas is not None else "Não informado"
        print(f"\nHTTP final: {status} | tempo: {resultado['tempo_segundos']:.3f} s")
        print(f"Tentativas da etapa 4: {tentativas_texto}")
        resumo.append((titulo, status, tentativas_texto, banco["lancamentos"]))

    print("\n" + "=" * 78)
    print(f"{'CENÁRIO':<25}{'HTTP':<9}{'TENTATIVAS E4':<20}{'COBRANÇAS':<12}")
    for titulo, status, tentativas, cobrancas in resumo:
        print(f"{titulo:<25}{status:<9}{tentativas:<20}{cobrancas:<12}")
    print("\nE4 significa etapa 4. Tempos incluem pausas didáticas e backoff de 1/2/4 s.")


if __name__ == "__main__":
    try:
        main()
    except (URLError, TimeoutError, RemoteDisconnected, OSError) as erro:
        print(f"\nFalha de comunicação: {erro}")
        print("Confira se pagamentos.py e pedidos.py estão rodando.")
    except (ValueError, KeyError, TypeError) as erro:
        print(f"\nResposta inesperada: {erro}. Confira as versões dos três arquivos.")
    except KeyboardInterrupt:
        print("\nDemonstração interrompida.")
