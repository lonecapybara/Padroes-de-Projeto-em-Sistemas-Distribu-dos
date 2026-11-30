import requests
import time

url = "http://127.0.0.1:5000/produto"

print("Enviando requisição ao servidor...")

inicio = time.time()

try:
    resposta = requests.get(url)

    fim = time.time()

    print("Resposta recebida!")
    print("Dados:", resposta.json())
    print(f"Tempo de espera: {fim - inicio:.2f} segundos")

except requests.RequestException as erro:
    print("Erro na requisição:", erro)
