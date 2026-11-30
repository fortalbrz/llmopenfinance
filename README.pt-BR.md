# llm open finance

Converse com os dados dos seus próprios bancos direto do terminal. O `llmopenfinance` é um chat de com um assistente financeiro baseado em LLM
(**Claude**, **Codex**, **Gemini** (sem API pagas, apenas com login OAuth) ou um modelo local do **Ollama** / **llama.cpp**, tudo por meio do [pyllmrouter](https://github.com/fortalbrz/pyllmrouter)). Ele responde perguntas sobre suas contas, cartões de crédito, investimentos e empréstimos, usando dados obtidos por:

 - **Open Finance Brasil** via [Pluggy](https://pluggy.ai).
 - **Open Finance Estados Unidos** via [Teller](https://teller.io/).

As respostas são mantidas consistentes (sem alucinação) por um meio de SQL determinístico  local.

- [[English docs](README.md)]

![web client](docs/img/img001.png)

```text
$ llmopenfinance
Assistente financeiro pronto. Comandos: /ajuda  /resumo (dados enviados ao modelo)  /sync  /reset  /historico  sair
======================================================================

Você: Quais assinaturas eu tenho?

Assistente:
 ↳ consultando detect_subscriptions(months=12)
  | Serviço | Valor    | Última cobrança | Custo anual |
  |---------|----------|-----------------|-------------|
  | Netflix | R$ 55,90 | 08/11/2026      | R$ 670,80   |
  | Spotify | R$ 21,90 | 12/11/2026      | R$ 262,80   |
...
```

Exemplos de perguntas (as respostas vêm em português do Brasil por padrão; defina `LLMOPENFINANCE_LANG=en` para
receber em inglês, veja [Idioma](#idioma)):

- *Quais serviços eu assino?*
- *Quanto gasto por mês com compras online?*
- *Como posso melhorar minhas finanças?*
- *Quais foram minhas 3 maiores despesas em novembro?*
- *Quanto ainda devo no empréstimo e qual é o CET?*


## Open Finance Brasil

### Conectando Bancos Brasileiros (Open Finance Brasil) no Meu Pluggy e Gerando Tokens

Antes de começar:
1. Conectar suas contas bancárias via Open Finance no **Meu Pluggy** ( [meu.pluggy.ai](https://meu.pluggy.ai) ).
2. Obter credenciais (`Client ID` e `Client Secret`) no **Dashboard da Pluggy** ( [dashboard.pluggy.ai](https://dashboard.pluggy.ai) ).

---

### Parte 1: Como conectar seus bancos no Open Finance (`meu.pluggy.ai`)

O **Meu Pluggy** ( [meu.pluggy.ai](https://meu.pluggy.ai) ) é o portal gratuito da Pluggy voltado para **uso pessoal** (acompanhar gastos, alimentar planilhas, sistemas próprios ou agentes de IA com os dados das suas próprias contas).

> **Importante:** A Pluggy é uma instituição regulada pelo Banco Central do Brasil. O compartilhamento é feito diretamente pelo fluxo oficial do Open Finance do seu banco.

#### Passo 1: Crie sua conta no Meu Pluggy
1. Acesse [https://meu.pluggy.ai](https://meu.pluggy.ai).
2. Clique para criar uma nova conta utilizando seu **e-mail** e uma **senha**.
3. O cadastro é imediato (self-service), sem necessidade de convite ou aprovação manual.

#### Passo 2: Inicie a conexão com o seu banco
1. Após fazer login no painel do Meu Pluggy, clique no botão **"Conectar Minha Conta"**.
2. Na lista de instituições financeiras, pesquise e selecione o banco que deseja conectar (ex.: Nubank, Itaú, Inter, Banco do Brasil, Bradesco, Santander, etc.).

#### Passo 3: Autorize o compartilhamento no Open Finance
1. Você será redirecionado automaticamente para o **aplicativo ou site oficial do seu banco**.
2. Faça login normalmente no seu banco e revise as permissões de compartilhamento de dados (saldos, extratos, cartões, investimentos).
3. Confirme a autorização dentro do ambiente do banco.

> ⚠️ **Atenção (Principal causa de erro):** Vá até a última tela de confirmação do seu banco e **aguarde o redirecionamento automático de volta para o Meu Pluggy**. Fechar o app ou voltar manualmente antes da conclusão cancela o vínculo.

#### Passo 4: Verifique se a conexão foi concluída
1. De volta ao painel do Meu Pluggy, verifique se a conta aparece na sua lista exibindo **saldo** e **extrato**.
2. Caso a conta não apareça, refaça o processo de autorização.
3. Possui contas em outros bancos? Basta clicar em **"Conectar Minha Conta"** novamente e repetir o processo para cada instituição.

---

### Parte 2: Como criar credenciais e gerar tokens (`dashboard.pluggy.ai`)

Para consumir os dados via API (ou integrar em ferramentas externas), você precisará criar uma aplicação no **Dashboard da Pluggy**, obter suas credenciais e gerar um token de autenticação.

#### Passo 1: Crie sua conta no Dashboard
1. Acesse [https://dashboard.pluggy.ai](https://dashboard.pluggy.ai).
2. Cadastre sua conta — **recomenda-se usar o mesmo e-mail** cadastrado no `meu.pluggy.ai`.
3. *Nota:* Caso apareça um aviso sobre período de teste (ex.: 15 dias), você pode ignorá-lo para o fluxo de uso pessoal integrado ao Meu Pluggy.

#### Passo 2: Crie uma Aplicação
1. No menu do Dashboard, vá na seção de **Aplicações** e clique para criar uma nova aplicação.
2. Dê um nome identificador (ex.: `Minhas Finanças Pessoais`).
3. Uma única aplicação é suficiente para acessar todas as contas bancárias que você conectou na Parte 1.

#### Passo 3: Copie o `Client ID` e o `Client Secret`
1. Abra a aplicação recém-criada e acesse a aba **"Aplicação"** (ou configurações de credenciais).
2. Localize e copie os dois valores:
   - **`Client ID`**: identificador único da aplicação (formato UUID).
   - **`Client Secret`**: chave secreta da aplicação (novas chaves costumam começar com `pluggy_sk_`).

> 🔒 **Boas práticas de segurança:**
> - O `Client Secret` pode ser exibido **apenas uma vez** no momento da criação. Guarde-o em um local seguro (gerenciador de senhas ou arquivo `.env`). Se perdê-lo, você precisará rotacionar/gerar um novo no Dashboard.
> - **Nunca** exponha o `Client Secret` em código front-end, aplicativos mobile ou repositórios públicos (GitHub).


## Open Finance Estados Unidos

  - TODO

## Início rápido

```powershell
# 1. Instalação (somente com uv)
uv sync

# 2. Credenciais (clientId/clientSecret da aplicação Pluggy, em dashboard.pluggy.ai)
$env:PLUGGY_USERNAME = "<clientId>"
$env:PLUGGY_PASSWORD = "<clientSecret>"

# 3. Um provedor de LLM (veja "Provedores de LLM" abaixo): chave de API, login ou servidor local
$env:ANTHROPIC_API_KEY = "<chave>"              # ex.: Claude pela API da Anthropic

# 4. Conecte seus bancos (MeuPluggy, gratuito para uso pessoal) — veja docs/pluggy-setup.md
uv run llmopenfinance items add <item-id>       # item ids copiados do painel da Pluggy
#   ou: uv run llmopenfinance connect           # abre o widget Pluggy Connect no navegador

# 5. Chat (sincroniza primeiro)
uv run llmopenfinance                           # detecta o primeiro provedor utilizável
uv run llmopenfinance --provider anthropic      # um provedor específico
uv run llmopenfinance --provider ollama --model qwen3.5:9b   # 100% local
```

## Provedores de LLM

A camada de LLM é o [pyllmrouter](https://github.com/fortalbrz/pyllmrouter), o único serviço de LLM usado por este projeto
(ele é instalado do GitHub junto com o projeto: `uv sync`). Escolha o provedor com `--provider <nome>`, com a variável
`LLMOPENFINANCE_PROVIDER`, ou omita para o pyllmrouter detectar automaticamente.

| `--provider` | Backend | Requer |
|---|---|---|
| `claude-agent-token` | Claude Agent SDK, token de longa duração | `CLAUDE_CODE_OAUTH_TOKEN` |
| `claude-agent-login` | Claude Agent SDK, login da CLI do Claude | `claude auth login` |
| `anthropic` (alias `claude`) | API de Mensagens da Anthropic | `ANTHROPIC_API_KEY` |
| `gemini` | API do Gemini | `GEMINI_API_KEY` |
| `antigravity` | Gemini pela CLI Antigravity (`agy`) | `agy` autenticado |
| `codex` | OpenAI Codex (plano ChatGPT ou chave de API) | `codex login` |
| `ollama` | Servidor Ollama local | servidor em execução (`OLLAMA_SERVER`) |
| `llamacpp` | `llama-server` do llama.cpp local | servidor em execução (`LLAMACPP_SERVER`) |

- **Escolhido explicitamente** (`--provider` ou `LLMOPENFINANCE_PROVIDER`): esse provedor é usado, nunca trocado. Um
  nome desconhecido encerra o programa com código 2 e a lista de nomes válidos; um provedor inutilizável (sem chave,
  SDK ou servidor) é informado antes de o chat começar.
- **Não escolhido** (ou `auto`): o pyllmrouter lê a própria variável `LLMROUTER_PROVIDER` e, na falta dela, testa os
  provedores na ordem da tabela e usa o primeiro que funcionar. Uma máquina com `ANTHROPIC_API_KEY` definida escolhe,
  portanto, o Claude; use `--provider ollama` para ficar local.
- `--model` (ou a variável do próprio provedor, como `OLLAMA_MODEL`) escolhe o modelo; vazio significa o padrão do
  provedor.
- `uv run pyllmrouter providers` mostra por que cada provedor está ou não disponível; `uv run pyllmrouter describe` lista
  todos os aliases.
- O pyllmrouter é uma API de chat em texto simples, então as ferramentas são chamadas por um pequeno protocolo de texto,
  igual em todos os provedores (veja [docs/architecture.md](docs/architecture.md#how-tools-are-called)). Modelos locais
  pequenos o seguem com menos confiabilidade que os modelos hospedados grandes.

## Comandos

| Comando | O que faz |
|---|---|
| `llmopenfinance` / `llmopenfinance chat` | Chat interativo. Sincroniza primeiro; para pular, use `--no-sync` |
| `llmopenfinance server [--host H] [--port N]` | Serve o mesmo chat como uma página web local (requer `uv sync --extra web`) |
| `llmopenfinance ask "pergunta"` | Faz uma única pergunta e encerra |
| `llmopenfinance sync [--force]` | Baixa contas, transações, faturas de cartão, investimentos e empréstimos |
| `llmopenfinance status` | Mostra as conexões, as datas de validade do consentimento e a quantidade de registros locais |
| `llmopenfinance connect [--sandbox]` | Conecta contas pelo widget Pluggy Connect em uma página local |
| `llmopenfinance items add/list/remove` | Gerencia os item ids da Pluggy registrados |

Opções globais: `--provider <provedor do pyllmrouter>|auto`, `--model <id>`, `--db <arquivo>`, `-v`.
Veja [docs/usage.md](docs/usage.md) para a referência completa.

## Idioma

O aplicativo fala português do Brasil (`pt-BR`, o padrão) ou inglês (`en`): a ajuda dos comandos, todas as mensagens,
o prompt de sistema do assistente e as respostas dele. Escolha o idioma com a variável de ambiente
`LLMOPENFINANCE_LANG`. Não existe opção de linha de comando para isso.

```powershell
$env:LLMOPENFINANCE_LANG = "en"    # ou "pt-BR"
uv run llmopenfinance
```

- Em inglês, os valores aparecem como `R$ 1,234.56` e as datas como `YYYY-MM-DD`. Em português continuam `R$ 1.234,56` e `DD/MM/AAAA`.
- Um valor não suportado interrompe o programa com uma mensagem curta no stderr e código de saída 2.
- Dados armazenados, como os nomes das categorias (`Alimentação`), nunca são traduzidos, e os comandos do chat
  nos dois idiomas (`/ajuda` e `/help`, `/resumo` e `/summary`, `sair` e `exit`) funcionam em qualquer um deles.

## Chat web

O `llmopenfinance server` serve o mesmo assistente como uma página de chat no seu navegador, com botões para `/help`,
`/summary`, `/sync`, `/reset` e `/history` e um idioma que segue o `LLMOPENFINANCE_LANG`. Ele requer o extra opcional
`web` (Flask e Waitress):

```powershell
uv sync --extra web
uv run llmopenfinance server                    # sincroniza, imprime uma URL com token e abre o navegador
uv run llmopenfinance server --no-browser --no-sync --port 8123
```

Opções: `--host` (padrão `127.0.0.1`), `--port` (`8000`), `--threads` (`4`, no mínimo 2), `--browser/--no-browser`,
`--sync/--no-sync` e `--sql/--no-sql` (as duas últimas funcionam como no `chat`); as opções globais `--provider` e
`--model` escolhem o LLM. Sem o extra, o comando imprime a linha de instalação e termina com código de saída 1.

Segurança, em resumo (detalhes em [docs/usage.md](docs/usage.md#server)):

- Ele escuta apenas no endereço de loopback, a menos que você informe outro `--host`; nesse caso a página trafega por
  **HTTP simples** e o `server` exibe um aviso. Com um host curinga (`0.0.0.0`, `::`), somente o token protege o acesso.
- Cada execução cria um novo token secreto. A URL com o token (`http://127.0.0.1:8000/?token=...`) é impressa uma única
  vez e nunca é registrada em log; o navegador a guarda em um cookie `HttpOnly` e a barra de endereços a descarta.
- Requisições cujo cabeçalho `Host` não seja o deste servidor são recusadas (proteção contra DNS rebinding).
- Um processo do servidor mantém uma única conversa, compartilhada por todas as abas. Uma requisição que chega enquanto
  o assistente está ocupado é recusada com "ocupado"; as requisições não entram em fila.

## Como funciona

```text
API Pluggy ──sync──▶ DuckDB (local) ──somente leitura──▶ ferramentas ◀──chamadas de ferramentas── LLM (qualquer provedor do pyllmrouter)
                          │                                                                       ▲
                          └──── resumo financeiro (agregados) ────────────────────────────────────┘ prompt de sistema
```

- A **sincronização** (`sync.py`) baixa o histórico completo de cada item. Ela é incremental por item e ignora itens sem alterações.
  Um item ou produto que falhe é reportado, e o restante da sincronização continua.
- O **enriquecimento local** (`categorize.py`):
  - Cada transação recebe uma categoria em pt-BR e um *tipo*: despesa, estorno, receita, transferência ou investimento.
  - Pagamentos de fatura de cartão e transferências entre suas próprias contas nunca são contados como gasto.
  - Isso continua funcionando mesmo depois que a categorização paga da Pluggy termina ao fim do período de teste.
- O **assistente** (`agent.py`, `tools.py`, `analytics.py`):
  - O prompt de sistema leva um resumo compacto das suas finanças.
  - O modelo chama ferramentas SQL determinísticas para obter os detalhes, então os números que ele informa vêm dos seus dados.
  - Para provedores remotos há também uma saída de emergência `run_sql`, protegida (desligada por padrão nos locais).

Detalhes: [docs/architecture.md](docs/architecture.md).

## Privacidade

Com um provedor local (`ollama` ou `llamacpp`), nada sai da sua máquina além da própria sincronização com a Pluggy.
Com qualquer outro provedor, o resumo e as linhas devolvidas pelas ferramentas são enviados ao serviço desse provedor, e o
chat exibe um aviso dizendo isso. Cada resultado de ferramenta é limitado a 100 linhas, mas o `run_sql` (ativado por
padrão nos provedores remotos) pode selecionar qualquer coluna, inclusive o registro bruto completo da Pluggy de uma
transação. Use `--no-sql` para limitar o modelo às ferramentas curadas. O banco de dados local
fica em `~/.llmopenfinance/finance.duckdb` (altere com `--db` ou `LLMOPENFINANCE_DB`).

## Desenvolvimento

```powershell
uv run ruff format . ; uv run ruff check . ; uv run pyrefly check ; uv run pytest
```

Os testes usam payloads sintéticos da Pluggy, `httpx.MockTransport` e um chat do pyllmrouter com backend roteirizado, então nunca acessam a rede.
O limite mínimo de cobertura é de 90%. Veja [AGENTS.md](AGENTS.md).


## Autor

- **[Jorge Albuquerque](mailto:quantamentalguy@gmail.com)**, Ph.D. [[LinkedIn](https://www.linkedin.com/in/jorgealbuquerque)] [[X](https://x.com/quantamentalguy)]
- GitHub: [fortalbrz/llmopenfinance](https://github.com/fortalbrz/llmopenfinance)
- Companion project: [fortalbrz/pyllmrouter](https://github.com/fortalbrz/pyllmrouter) (Camada de LLM, reutilizável em outros projetos)
- Também confira o projeto [ollama2cpp](https://github.com/fortalbrz/ollama2cpp) para um migração simples e otimizada do servidor LLM local [Ollama](https://ollama.com/) para [llamma-cpp](https://llama-cpp.com/) (aumente a taxa de geração de tokens local com tunning)

## Licença

[MIT](LICENSE)

O projeto complementar [pyllmrouter](https://github.com/fortalbrz/pyllmrouter) também está sob a licença MIT.
