"""Funções de apoio às demos (impressão e espera)."""
import os
import time

PEDIDOS_URL = os.getenv("PEDIDOS_URL", "http://localhost:8001")
COBRANCA_URL = os.getenv("COBRANCA_URL", "http://localhost:8002")

NEGRITO, VERDE, VERMELHO, AMARELO, CIANO, FIM = (
    "\033[1m", "\033[32m", "\033[31m", "\033[33m", "\033[36m", "\033[0m")


def titulo(texto: str) -> None:
    print(f"\n{NEGRITO}{CIANO}{'=' * 70}\n{texto}\n{'=' * 70}{FIM}")


def passo(texto: str) -> None:
    print(f"{AMARELO}→ {texto}{FIM}")


def resultado(linhas: list[tuple[str, object, bool | None]]) -> None:
    """Imprime uma tabela 'métrica | valor', com ✔/✘ quando houver avaliação."""
    largura = max(len(m) for m, _, _ in linhas)
    for metrica, valor, ok in linhas:
        marca = "" if ok is None else (f"  {VERDE}✔{FIM}" if ok else f"  {VERMELHO}✘{FIM}")
        print(f"   {metrica:<{largura}} : {NEGRITO}{valor}{FIM}{marca}")


def esperar_estabilizar(medir, minimo: float = 3.0, maximo: float = 40.0) -> None:
    """Espera até a medição parar de mudar por 'minimo' segundos."""
    ultimo, desde, inicio = None, time.time(), time.time()
    while time.time() - inicio < maximo:
        atual = medir()
        if atual != ultimo:
            ultimo, desde = atual, time.time()
        elif time.time() - desde >= minimo:
            return
        time.sleep(0.5)


def esperar_http(url: str, maximo: float = 30.0) -> None:
    import requests
    inicio = time.time()
    while time.time() - inicio < maximo:
        try:
            if requests.get(f"{url}/saude", timeout=1).ok:
                return
        except requests.RequestException:
            pass
        time.sleep(0.3)
    raise SystemExit(f"{url} não respondeu")
