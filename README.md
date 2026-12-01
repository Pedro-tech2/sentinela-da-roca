# Sentinela da Roça

Monitoramento automático de energia, roteador/Wi-Fi e acesso à internet. O coletor pode rodar em um celular Android com Termux e guardar as leituras e os eventos em um banco SQLite. No Windows, o modo de simulação permite experimentar o projeto sem celular.

> As informações servem como registro de monitoramento e não substituem medições oficiais da concessionária ou da operadora.

## Arquitetura

```text
Celular Android / Windows em simulação
                 |
                 v
       coletor.monitoramento
       bateria e conectividade
                 |
                 v
          coletor.estados
       classificação + debounce
                 |
                 v
        coletor.banco (SQLite) <------> coletor.notificacoes
                 |                            |
                 v                            v
         dashboard Streamlit           API do Telegram
                 |
                 v
        Relatórios Markdown e CSV
```

O coletor grava uma leitura a cada `INTERVALO_SEGUNDOS`. Para evitar alarmes breves, uma falha precisa aparecer em duas leituras consecutivas para abrir um evento. Energia tem prioridade: quando o carregador está desconectado, os testes de roteador e internet não são usados para criar eventos duplicados.

## Estrutura

```text
coletor/       monitoramento, estados, SQLite, Telegram e loop do coletor
dashboard/     painel Streamlit, consultas e relatórios
tests/         testes automatizados
.env.example   modelo das configurações locais
```

## Requisitos

- Python 3.10 ou superior.
- Windows para desenvolvimento ou Android com Termux para monitoramento real.
- Termux:API instalado no Android para ler o estado da bateria.

O coletor usa a biblioteca padrão do Python e `requests`. O painel usa também pandas e Streamlit. Os testes usam pytest.

## Configuração local

Na pasta do projeto, crie o arquivo `.env` a partir do exemplo:

```powershell
Copy-Item .env.example .env
```

Edite `.env` com um editor de texto. Configurações disponíveis:

```text
ROUTER_IP=192.168.1.1
INTERVALO_SEGUNDOS=60
HOST_INTERNET=8.8.8.8
TARIFA_KWH=0.0
TELEGRAM_BOT_TOKEN=
TELEGRAM_CHAT_ID=
SIMULACAO=1
DATABASE_PATH=sentinela.db
```

- `ROUTER_IP`: endereço local do roteador. É necessário no modo real.
- `INTERVALO_SEGUNDOS`: tempo entre as leituras; deve ser maior que zero.
- `HOST_INTERNET`: endereço externo usado para testar conectividade.
- `TELEGRAM_BOT_TOKEN` e `TELEGRAM_CHAT_ID`: opcionais; mantenha os valores somente no `.env`.
- `SIMULACAO`: use `1` no computador e `0` no Android.
- `DATABASE_PATH`: caminho do banco SQLite. Caminhos relativos são resolvidos a partir da pasta do projeto ao usar o dashboard; para evitar ambiguidades, use um caminho absoluto ao configurar um local personalizado.

O `.env` e os bancos SQLite estão no `.gitignore`. Não compartilhe o `.env`, não publique tokens e não cole credenciais em capturas de tela. Sem configuração do Telegram, o coletor continua funcionando e mantém as notificações na fila local.

## Windows: testar em modo simulado

Abra um terminal PowerShell na pasta do projeto. Instale as dependências do coletor:

```powershell
python -m pip install -r requirements-coletor.txt
```

Copie `.env.example` para `.env` se ainda não o fez e ajuste:

```text
SIMULACAO=1
INTERVALO_SEGUNDOS=2
```

Inicie o coletor:

```powershell
python -m coletor.main
```

O terminal mostrará as leituras e os eventos simulados de roteador, internet e energia. O ciclo de demonstração se repete até ser interrompido. Pressione `Ctrl+C` para parar. Os dados ficam no arquivo indicado por `DATABASE_PATH` (por padrão, `sentinela.db` na pasta do projeto).

Em outro terminal, instale os requisitos do dashboard e abra o painel:

```powershell
python -m pip install -r requirements-dashboard.txt
python -m streamlit run dashboard/app.py
```

O Streamlit mostrará um endereço local, normalmente `http://localhost:8501`, e abrirá o navegador. Se ainda não houver dados, deixe o coletor rodando em um terminal separado. O painel lê o mesmo banco SQLite do coletor.

Para permitir acesso pelo celular na rede local ou por Tailscale, inicie o dashboard vinculando-o a todas as interfaces:

```powershell
python -m streamlit run dashboard/app.py --server.address 0.0.0.0
```

No navegador mobile, a aba **Consumo de Energia** permite registrar o consumo diário, semanal ou mensal por valor direto em kWh, por potência e tempo de uso, ou pela diferença entre leituras do medidor CEMIG. A tarifa opcional `TARIFA_KWH` no `.env` é usada para estimar o custo em reais. Os registros ficam na tabela SQLite `consumo_energia` e podem ser exportados em CSV ou Markdown.

Para executar os testes:

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest
```

Os testes usam bancos temporários e não enviam mensagens reais ao Telegram.

## Android: instalar e executar no Termux

1. Instale o Termux e o aplicativo Termux:API pela mesma fonte. Não misture, por exemplo, uma instalação do Termux pelo F-Droid com o complemento Termux:API de outra fonte.
2. Abra o Termux e atualize os pacotes:

   ```sh
   pkg update
   pkg upgrade
   pkg install python termux-api
   ```

3. Instale o aplicativo Termux:API no Android, abra-o se solicitado e conceda as permissões necessárias.
4. Copie a pasta do projeto para o celular. Uma opção é compartilhar/transferir a pasta do computador para o Android e colocá-la em `~/sentinela_da_roca`. Outra opção é clonar seu repositório, se o projeto estiver publicado.
5. No Termux, entre na pasta do projeto e instale as dependências leves do coletor:

   ```sh
   cd ~/sentinela_da_roca
   python -m pip install -r requirements-coletor.txt
   ```

6. Copie `.env.example` para `.env` e edite as configurações:

   ```sh
   cp .env.example .env
   nano .env
   ```

   Configure `SIMULACAO=0`, `ROUTER_IP` com o endereço do roteador e, se desejar alertas, as credenciais do Telegram. Guarde o token apenas no `.env`.

7. Teste se o Termux:API responde:

   ```sh
   termux-battery-status
   ```

   O comando deve mostrar um JSON com o percentual e a situação de carregamento. Se não for encontrado, confirme que o app Termux:API e o pacote `termux-api` estão instalados e vieram da mesma fonte que o Termux.

8. Permita que o processador permaneça ativo e inicie o coletor:

   ```sh
   termux-wake-lock
   python -m coletor.main
   ```

   Mantenha essa sessão do Termux aberta. Nas configurações do Android, permita que o Termux rode em segundo plano e, se o aparelho oferecer essa opção, desative a otimização de bateria para o Termux. O Android ou o fabricante ainda pode encerrar processos em segundo plano; confira o telefone após reinicializações ou atualizações.

9. Para parar o coletor, pressione `Ctrl+C`. Depois, libere o wake lock:

   ```sh
   termux-wake-unlock
   ```

Não execute uma segunda instância do coletor usando o mesmo banco simultaneamente.

## Copiar o banco do celular para o computador

O método mais simples é usar o armazenamento compartilhado do Android:

1. No Termux, autorize o acesso ao armazenamento, se ainda não fez isso:

   ```sh
   termux-setup-storage
   ```

2. Pare o coletor ou copie o banco enquanto ele está parado, para evitar copiar uma gravação em andamento.
3. Copie o arquivo para a pasta Download:

   ```sh
   cp ~/sentinela_da_roca/sentinela.db ~/storage/downloads/sentinela.db
   ```

4. Transfira o arquivo `sentinela.db` para o computador por USB, nuvem ou outro método de sua preferência. Não envie o `.env`: ele pode conter o token do bot.
5. No dashboard do computador, informe o caminho do banco copiado na barra lateral. Ou ajuste `DATABASE_PATH` no `.env` do computador.

Se `DATABASE_PATH` apontar para um nome diferente de `sentinela.db`, substitua o nome nos comandos acima.

## Dashboard e relatórios

O painel apresenta o estado atual, bateria, contagem de eventos por tipo na semana e no mês, duração total e média, gráficos, eventos recentes e filtro por período. Use os botões no fim da página para baixar:

- relatório Markdown com o resumo e as 10 maiores interrupções;
- CSV com os eventos do período, adequado para abrir em planilhas.

O período filtra os eventos pela data em que começaram. Eventos ainda abertos aparecem como “Em andamento”; sua duração é calculada até a hora da consulta.

## Limitações conhecidas

- Os testes de conectividade usam `ping`. Alguns roteadores, redes ou hosts bloqueiam ICMP, o que pode produzir uma falha aparente mesmo com algum acesso funcionando.
- A classificação depende de o Android informar corretamente o estado do carregador pelo Termux:API.
- O horário registrado depende do relógio e do fuso configurados no celular.
- O monitoramento automático fornece evidências auxiliares; não é uma medição oficial de energia ou de disponibilidade da operadora.
