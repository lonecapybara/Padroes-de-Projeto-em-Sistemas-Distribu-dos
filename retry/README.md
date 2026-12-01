# Retry com Exponential Backoff e transações

Projeto acadêmico de Sistemas Distribuídos do curso de Engenharia de Computação da UFAL. Dois serviços Python se comunicam por HTTP em localhost e demonstram uma operação com quatro etapas, Retry com Exponential Backoff, commit, rollback e consulta após perda da resposta.

## Operação demonstrada

| Etapa | Escrita no banco |
|---|---|
| 1 | Registrar pagamento fictício |
| 2 | Registrar reserva fictícia |
| 3 | Registrar lançamento |
| 4 | Registrar confirmação |

As etapas pertencem à mesma transação SQLite do serviço de pagamentos. As três primeiras são executadas uma vez e permanecem pendentes. No cenário temporário, a etapa 4 falha nas três primeiras tentativas.

Com Retry, somente a etapa 4 é repetida, após esperas de **1, 2 e 4 segundos**. Quando funciona, o commit confirma as quatro etapas. Se as tentativas esgotarem, o rollback desfaz as alterações anteriores.

O rollback desfaz tudo junto. As mensagens seguintes verificam cada registro desfeito, com pausas para apresentação.

## Arquivos

| Arquivo | Função |
|---|---|
| pagamentos.py | Serviço na porta 8001, transação SQLite e Retry da etapa 4 |
| pedidos.py | Serviço na porta 8000, envio da operação e consulta após falha de comunicação |
| demonstracao.py | Execução guiada dos cenários e conferência do banco |

## Executar

Requer **Python 3.11 ou superior**. Usa somente a biblioteca padrão.

Abra três terminais na pasta do projeto. Se houver versões anteriores rodando nas portas 8000 e 8001, encerre-as com Ctrl+C.

No primeiro terminal, inicie pagamentos.

```powershell
py pagamentos.py
```

No segundo, inicie pedidos.

```powershell
py pedidos.py
```

No terceiro, execute a demonstração completa.

```powershell
py demonstracao.py --todos
```

Em Linux ou macOS, substitua `py` por `python3`.

Pressione **Enter antes de cada cenário** e mostre o terminal de pagamentos para acompanhar as etapas. O banco `pagamentos.db` é criado automaticamente. Cada execução gera novos pedidos.

Para somente os cenários com e sem Retry, use `py demonstracao.py`. Para executar sem pedir Enter, acrescente `--automatico`.

## Resultados esperados

| Cenário | Tentativas da etapa 4 | Resultado HTTP | Registros por etapa |
|---|---|---|---|
| Sem Retry | 1 | 503 | 0 / 0 / 0 / 0 após rollback |
| Com Retry | 4 | 200 | 1 / 1 / 1 / 1 após commit |
| Resposta perdida | Não informado na consulta | 200 após consulta | 1 / 1 / 1 / 1 |
| Tentativas esgotadas | 4 | 503 | 0 / 0 / 0 / 0 após rollback |

O cenário de resposta perdida fecha a conexão depois do commit. Pedidos consulta o resultado pelo identificador e verifica as quatro etapas e o valor registrado.

Pagamentos também reconhece reenvios diretos com o mesmo identificador, evitando nova cobrança. Reutilizar uma chave confirmada com valor ou cenário diferente retorna HTTP 409.

## Ritmo da apresentação

O padrão é uma pausa didática de dois segundos entre mensagens. Ela é independente do backoff. Para acelerar testes, configure a variável de ambiente antes de iniciar pagamentos.

```powershell
$env:PAUSA_ETAPA = "0"
py pagamentos.py
```

Para voltar à apresentação pausada, encerre pagamentos, configure `$env:PAUSA_ETAPA = "2"` e inicie novamente. O tempo total exibido inclui pausas e backoff.

## Rotas

| Serviço | Método e rota | Uso |
|---|---|---|
| Pedidos | POST /pedidos/sem-retry | Executar com uma tentativa da etapa 4 |
| Pedidos | POST /pedidos/com-retry | Executar com até quatro tentativas da etapa 4 |
| Pagamentos | POST /cobrancas/{pedido} | Processar a transação ou recuperar pagamento existente |
| Pagamentos | GET /pagamentos/{pedido} | Consultar registros e valor do pedido |

Os POSTs de pedidos aceitam JSON com `valor_centavos` (inteiro positivo, padrão 10000) e `cenario` (padrão temporario). Os cenários disponíveis são `temporario`, `persistente`, `resposta-perdida` e `normal`. Pagamentos recebe também o booleano `usar_retry`.

## Limites da demonstração

Os pagamentos e as reservas são fictícios. A transação é local ao banco de pagamentos. Uma sequência já confirmada em bancos independentes exigiria compensações.

Manter uma transação de escrita aberta durante as esperas bloqueia outras escritas. A trava também serializa as cobranças para tornar os logs didáticos. A falha da etapa 4 é simulada antes de sua escrita. Falhas reais que invalidem uma transação podem exigir reiniciá-la integralmente.

Cada POST externo em pedidos gera uma nova chave. A idempotência do serviço de pagamentos usa o identificador recebido. Pedidos não retoma automaticamente operações após queda do processo. A consulta pode deixar um resultado pendente se não conseguir confirmá-lo.

O timeout HTTP de pedidos é 120 segundos e o da demonstração é 240 segundos, para comportar as pausas. O backoff é determinístico, sem jitter. O projeto serve à demonstração local.

O banco gerado e os arquivos temporários são excluídos pelo .gitignore.
