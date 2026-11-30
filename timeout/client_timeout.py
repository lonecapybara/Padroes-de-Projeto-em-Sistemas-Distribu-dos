import requests
import time
 
import requests
import time
 
url = "http://127.0.0.1:5000/produto"
 

TIMEOUT_CONEXAO = 1
TIMEOUT_LEITURA = 4
 
RESPOSTA_INDISPONIVEL = {
    "produto": None,
    "disponivel": None,
    "mensagem": "Consulta indisponível no momento. Tente novamente mais tarde.",
}
 
 
def consultar_produto():

    inicio = time.time()
 
    try:
        resposta = requests.get(url, timeout=(TIMEOUT_CONEXAO, TIMEOUT_LEITURA))
        resposta.raise_for_status()
 
        fim = time.time()
        print("Resposta recebida!")
        print("Dados:", resposta.json())
        print(f"Tempo de espera: {fim - inicio:.2f} segundos")
        return resposta.json()
 
    except requests.exceptions.Timeout:
        fim = time.time()
        print("Timeout: o servidor demorou demais para responder.")
        print(f"Tempo de espera: {fim - inicio:.2f} segundos")
 
        # Falha controlada: avisa o usuário em vez de travar ou mostrar dado antigo
        print(RESPOSTA_INDISPONIVEL["mensagem"])
        return RESPOSTA_INDISPONIVEL
 
    except requests.exceptions.RequestException as erro:
        print("Erro na requisição:", erro)
        return None
 
 
if __name__ == "__main__":
    print("Enviando requisição ao servidor...")
    consultar_produto()
