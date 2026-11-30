from flask import Flask 
import time

app = Flask(__name__)


@app.route("/produto")
def consultar_produto():
    print("Requisição recebida pelo servidor.")

    print("Processando consulta...")
    time.sleep(5)

    print("Consulta finalizada.")

    return {
        "produto": "Notebook",
        "disponivel": True
    }


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)
