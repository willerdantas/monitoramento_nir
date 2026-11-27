# Monitoramento de Leitos NIR

Sistema do Núcleo Interno de Regulação (NIR) do Hospital de Messejana para
acompanhar relatórios de alta, altas efetivadas e a liberação de leitos.

- **Painel de chamadas** (`/`, página inicial, público, para TV): mostra os
  relatórios de alta e as altas efetivadas e chama por voz cada movimentação nova.
- **Dashboard** (`/dashboard`): totais e gráficos por dia, com média e mediana.
- **Relatórios** (`/relatorios`): tempos médios entre relatório de alta, alta
  efetivada e nova ocupação do leito, e as listas de altas não efetivadas e
  efetivadas (com e sem nova ocupação).
- **Configuração** (`/configuracao`): conexões com a base hospitalar e com o
  banco do sistema, com teste de conexão.

Feito em Python (Flask) com PostgreSQL. O visual segue o do `projeto_painel`.

## Como funciona

O NIR usa duas conexões, configuradas na própria tela de Configuração:

| Conexão | Para que serve | Acesso |
|---|---|---|
| **Base hospitalar** | Lê internações, leitos e relatórios de alta (`t_internacao`, `t_internacao_leito`, `t_internacao_alta`, `t_leito`, `t_leito_interditado`, `t_clinica`, `t_destino`, `t_enfermaria`, `t_paciente`) | Somente leitura |
| **Banco do sistema** | Guarda os dados do NIR no schema `painel_nir` (usuários, perfis, auditoria). O schema e as tabelas são criados ao salvar a conexão | Leitura e escrita |

As conexões e a senha do usuário `admin` ficam criptografadas no arquivo
`config_nir.enc`. A chave fica em `.chave_config` (ou na variável
`NIR_CHAVE_CONFIG`). **Sem a chave, a configuração não pode ser lida:** guarde os
dois arquivos juntos no backup.

### Regras do painel

- Só internações (`t_internacao.isn_tipo_atendimento = 1`), das clínicas da
  constante `CLINICAS_PAINEL` em `app.py`, sem leitos extras (`flg_extra = 'S'`)
  nem desativados (`flg_ativo = 'N'`).
- **Leitos interditados** (registro em `t_leito_interditado` sem
  `dat_liberacao`) somem das duas listas. Quando a interdição é liberada, o
  leito volta à lista e é chamado de novo.
- **Relatório de alta:** internação com registro em `t_internacao_alta` (vale o
  relatório mais recente) cujo paciente ainda está no leito, ou seja, o último
  movimento em `t_internacao_leito` está aberto (sem alta e sem destino).
- **Alta efetivada:** movimento com destino 1, 3 ou 4 (residência, outro
  hospital, óbito) que ainda é o último do leito. Quando o leito é ocupado de
  novo, sai da lista.
- As duas listas do painel são a **situação atual** e usam as mesmas consultas
  das listas "Altas não efetivadas" e "Altas efetivadas sem nova ocupação" da
  tela de Relatórios, que portanto mostram o mesmo que o painel (com os filtros
  de clínica e leito). O período de Relatórios vale para o histórico (altas com
  nova ocupação) e para os tempos médios.
- O servidor consulta a base hospitalar a cada 5 s (`NIR_INTERVALO_CHAMADAS`) e
  as TVs perguntam a cada 3 s se algo mudou; a carga no banco é a mesma com uma
  ou várias TVs. Sem painel aberto por 2 minutos, as consultas param.
- A voz é gerada no servidor com as vozes neurais da Microsoft (`edge-tts`) e
  **precisa de internet no servidor**. Só a frase da chamada é enviada (clínica,
  leito e status, sem dados do paciente). Sem internet, o painel usa a voz do
  navegador. Em cada TV é preciso clicar uma vez em **Ativar voz**.
- A rota da voz (`/api/voz`) é pública, mas só gera as frases do próprio painel
  (as chamadas recentes e a frase de teste); qualquer outro texto recebe 403.

> **Atenção:** a base hospitalar atual (schema `integra_local`) é uma
> cópia sincronizada do sistema de origem. Se a sincronização da
> `t_internacao_leito` atrasar, o painel mostra leitos já ocupados como livres ou
> ainda com relatório. Confira o campo `dat_sinc` quando os dados parecerem errados.

## Instalação com Docker Compose (recomendado)

Requisitos: Docker com o plugin Compose (`docker compose version`), acesso de
rede à base hospitalar e, no build, acesso ao PyPI (direto, por proxy ou por um
espelho). A voz neural precisa de internet no servidor; sem ela o painel usa a
voz do navegador.

1. Crie o `.env` a partir do modelo e preencha `SECRET_KEY` e `NIR_DB_SENHA`:

   ```bash
   cp .env.example .env
   python3 -c "import secrets; print(secrets.token_hex(32))"   # valor para SECRET_KEY
   ```

   O `.env` não vem no git: sem ele o compose para com
   `required variable SECRET_KEY is missing a value`. Se o servidor usa proxy ou
   um espelho do PyPI, preencha também `HTTP_PROXY`, `HTTPS_PROXY` e
   `PIP_INDEX_URL` no `.env`.

2. Suba os serviços:

   ```bash
   docker compose up -d --build
   ```

   - `nir`: a aplicação, em `http://<servidor>:5005` (porta definida por `NIR_PORTA`).
   - `db`: PostgreSQL 16 do banco do sistema (só acessível pela rede interna do compose).

3. Faça o primeiro acesso (veja abaixo) e, em **Configuração**, cadastre:
   - **Base hospitalar:** o endereço do servidor da base, banco, schema
     (ex.: `integra_local`) e um usuário de leitura.
   - **Banco do sistema:** servidor `db`, porta `5432`, banco/usuário/senha iguais
     a `NIR_DB_NOME`, `NIR_DB_USUARIO` e `NIR_DB_SENHA` do `.env`.

   Use **Testar conexão** antes de **Salvar**.

Dados persistentes ficam em dois volumes:

| Volume | Conteúdo |
|---|---|
| `nir_dados` (`/dados`) | `config_nir.enc` e `.chave_config` |
| `nir_db` | dados do PostgreSQL do sistema |

### Comandos úteis

```bash
docker compose logs -f nir                 # logs da aplicação
docker compose ps                          # estado e healthcheck
docker compose up -d --build               # atualizar depois de mudar o código
docker compose down                        # parar (os volumes continuam)

# backup da configuração do NIR (conexões, senha do admin e chave)
docker compose cp nir:/dados ./backup-dados-nir
```

### Levar uma configuração já existente para o Docker

Se o NIR já rodava fora do Docker, copie a configuração para o volume em vez de
refazer o primeiro acesso:

```bash
docker compose cp config_nir.enc nir:/dados/config_nir.enc
docker compose cp .chave_config nir:/dados/.chave_config
docker compose exec -u root nir chown nir:nir /dados/config_nir.enc /dados/.chave_config
docker compose restart nir
```

Depois, ajuste o **Banco do sistema** na Configuração: dentro do contêiner,
`localhost` é o próprio contêiner, então use `db` (o serviço do compose) ou o
endereço real do servidor de banco.

### Problemas comuns ao subir

| Mensagem | Causa e solução |
|---|---|
| `required variable SECRET_KEY` (ou `NIR_DB_SENHA`) `is missing a value` | Falta o `.env` na pasta do projeto: `cp .env.example .env` e preencha. |
| `pip install` com `Connection timed out`, `ProxyError` ou `CERTIFICATE_VERIFY_FAILED` | O servidor não alcança o pypi.org: defina `HTTPS_PROXY` (e `HTTP_PROXY`) ou `PIP_INDEX_URL` com o espelho interno no `.env` e rode `docker compose build --no-cache`. |
| `Bind for 0.0.0.0:5005 failed: port is already allocated` | Outro serviço usa a porta: troque `NIR_PORTA` no `.env`. |
| `docker: 'compose' is not a docker command` | Compose antigo: instale o plugin (`docker-compose-plugin`) ou use `docker-compose` com hífen. |
| Contêiner `nir` reiniciando sem parar | Veja `docker compose logs nir`. Se for `PermissionError` em `/dados`, o volume foi criado com outro dono: `docker compose exec -u root nir chown -R nir:nir /dados`. |
| `nir` não sobe e o `db` fica `unhealthy` | Veja `docker compose logs db`. Se `NIR_DB_SENHA` mudou depois do primeiro `up`, o PostgreSQL mantém a senha antiga do volume `nir_db`. |

## Execução local (sem Docker)

Requisitos: Python 3.12 ou mais novo.

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows (no Linux: source .venv/bin/activate)
pip install -r requirements.txt
cp .env.example .env              # preencha SECRET_KEY
python app.py                     # http://localhost:5005
```

`python app.py` usa o servidor do Flask, bom para testes. Em produção, use o
Docker (gunicorn) ou `gunicorn --workers 1 --threads 16 --bind 0.0.0.0:5005 wsgi:app`
em Linux.

> Use **um único processo** do gunicorn (com várias threads): o monitor do painel
> e o cache da voz ficam em memória, e com vários processos cada um consultaria a
> base hospitalar por conta própria.

## Primeiro acesso

1. Abra `/login` (botão **Entrar** do painel) e entre com o usuário **`admin`** e a **senha em branco**.
2. Defina a senha do administrador (mínimo de 8 caracteres).
3. Você é levado à **Configuração** para cadastrar as duas conexões.

O `admin` fica guardado no `config_nir.enc` (não no banco), para sempre ser
possível entrar e corrigir as conexões. Enquanto a senha não for definida,
qualquer pessoa pode fazer esse primeiro acesso: **faça-o logo depois de subir o
sistema.**

Depois de 5 senhas erradas seguidas do mesmo usuário no mesmo computador, o
login espera 1 minuto a cada nova tentativa.

## Variáveis de ambiente

| Variável | Obrigatória | Padrão | Descrição |
|---|---|---|---|
| `SECRET_KEY` | sim | — | Chave das sessões do Flask |
| `PORT` | não | `5005` | Porta de `python app.py` (no Docker é fixa em 5005) |
| `NIR_PORTA` | não | `5005` | Porta publicada no servidor pelo Docker Compose |
| `NIR_DB_NOME`, `NIR_DB_USUARIO`, `NIR_DB_SENHA` | sim, no Docker | `nir`, `nir`, — | Banco do sistema do serviço `db` |
| `NIR_DADOS_DIR` | não | pasta do código (`/dados` no Docker) | Onde ficam `config_nir.enc` e `.chave_config` |
| `NIR_CHAVE_CONFIG` | não | — | Chave de criptografia da configuração (no lugar do `.chave_config`) |
| `NIR_INTERVALO_CHAMADAS` | não | `5` | Segundos entre as consultas do painel à base hospitalar |
| `NIR_VOZ` | não | `pt-BR-FranciscaNeural` | Voz das chamadas (`pt-BR-AntonioNeural`, `pt-BR-ThalitaMultilingualNeural`) |
| `NIR_VOZ_VELOCIDADE` | não | `-5%` | Velocidade da voz (`+0%` = normal) |

## Estrutura

```
app.py               rotas, login e permissões, dashboard e relatórios
painel.py            dados do painel de chamadas, frases da voz e monitor em segundo plano
consultas.py         consultas SQL na base hospitalar e as regras de status dos leitos
banco_sistema.py     criação do schema painel_nir no banco do sistema
config_nir.py        configuração criptografada (conexões e senha do admin)
voz.py               voz neural das chamadas (edge-tts)
wsgi.py              entrada do gunicorn
tests/               testes automatizados (pytest, sem banco)
templates/           páginas (layout em _layout.html, filtros em _filtros.html)
static/css/          painel.css (estilo do projeto_painel) e nir.css (complementos)
static/js/           painel de chamadas, dashboard, relatórios, filtros, gráficos e Chart.js
Dockerfile           imagem da aplicação
docker-compose.yml   aplicação + PostgreSQL do sistema
```

## Testes

Os testes não precisam de banco: as consultas são trocadas por dados falsos e a
configuração fica numa pasta temporária (o `config_nir.enc` real não é tocado).

```bash
pip install -r requirements-dev.txt
python -m pytest
python -m pyflakes *.py tests
```

## Pendências conhecidas

- As telas **Usuários** e **Perfis** ainda são só formulários: o cadastro de
  usuários e perfis no banco do sistema não foi implementado. Hoje só o `admin` entra.
