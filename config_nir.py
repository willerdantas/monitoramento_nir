"""
config_nir.py

Configuração local do Monitoramento de Leitos NIR, no mesmo modelo do
config_banco.py do projeto_painel. Fica criptografada em config_nir.enc:

  admin_senha_hash  hash da senha do usuário "admin" (None = primeiro acesso,
                    entra sem senha e é obrigado a definir uma)
  hospital          conexão com a base hospitalar (só leitura: t_internacao...)
  sistema           conexão com o banco onde o NIR guarda os próprios dados
                    (schema painel_nir: usuários, perfis, auditoria...)

Cada conexão tem host, port, dbname, user e password; a hospitalar tem também
o schema onde estão as tabelas (vira o search_path das consultas).

Criptografia: Fernet (biblioteca cryptography). A chave vem da variável de
ambiente NIR_CHAVE_CONFIG ou, se ela não existir, do arquivo .chave_config,
gerado no primeiro salvamento. Sem a chave, o config_nir.enc não pode ser lido.

Os dois arquivos ficam na pasta NIR_DADOS_DIR (padrão: a pasta do código). No
Docker ela é um volume, para a configuração sobreviver à recriação do contêiner.

Subida sem .env (Docker): a chave das sessões é gerada em .chave_sessao, e a
senha do PostgreSQL do compose em NIR_SISTEMA_SENHA_ARQUIVO (volume que o
serviço db também lê). A conexão do sistema já aparece preenchida na tela de
Configuração, mas só vale depois de salva pelo admin.
"""

import json
import os
import re
import secrets

import psycopg
from cryptography.fernet import Fernet, InvalidToken
from psycopg import sql
from psycopg.rows import dict_row

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DADOS_DIR = os.getenv("NIR_DADOS_DIR") or BASE_DIR
ARQUIVO_CONFIG = os.path.join(DADOS_DIR, "config_nir.enc")
ARQUIVO_CHAVE = os.path.join(DADOS_DIR, ".chave_config")
ARQUIVO_CHAVE_SESSAO = os.path.join(DADOS_DIR, ".chave_sessao")
VARIAVEL_CHAVE = "NIR_CHAVE_CONFIG"

SCHEMA_SISTEMA = "painel_nir"
TIPOS = ("hospital", "sistema")
CAMPOS = {
    "hospital": ("host", "port", "dbname", "user", "password", "schema"),
    "sistema": ("host", "port", "dbname", "user", "password"),
}
PADROES = {"host": "", "port": "5432", "dbname": "", "user": "",
           "password": "", "schema": "public"}

# Banco do sistema sugerido na tela de Configuração (no Docker: o serviço db
# do compose). Variável vazia ou ausente = campo em branco.
VARIAVEIS_SISTEMA = {
    "host": "NIR_SISTEMA_HOST",
    "port": "NIR_SISTEMA_PORTA",
    "dbname": "NIR_SISTEMA_BANCO",
    "user": "NIR_SISTEMA_USUARIO",
}
VARIAVEL_SENHA_SISTEMA = "NIR_SISTEMA_SENHA_ARQUIVO"
# Banco que todo PostgreSQL tem: dali se cria o banco do sistema, se faltar.
BANCO_MANUTENCAO = "postgres"

# Tabelas da base hospitalar que o NIR consulta (app.py: painel, dashboard e relatórios).
TABELAS_HOSPITAL = (
    "t_clinica", "t_destino", "t_enfermaria", "t_internacao",
    "t_internacao_alta", "t_internacao_leito", "t_leito",
    "t_leito_interditado", "t_paciente",
)
# Limite de cada consulta do teste de conexão (as do painel podem demorar).
TEMPO_LIMITE_TESTE = "60s"

_SCHEMA_VALIDO = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class ConfiguracaoAusente(RuntimeError):
    pass


class ConfiguracaoIlegivel(ConfiguracaoAusente):
    pass


# ------------------------------------------------------------------ arquivo

def _fernet(criar=False):
    chave = os.environ.get(VARIAVEL_CHAVE)
    if not chave:
        try:
            with open(ARQUIVO_CHAVE, "rb") as f:
                chave = f.read().strip()
        except OSError:
            if not criar:
                return None
            chave = Fernet.generate_key()
            with open(ARQUIVO_CHAVE, "wb") as f:
                f.write(chave)
    return Fernet(chave)


def _ler():
    """Conteúdo decifrado; {} se o arquivo ainda não existe."""
    if not os.path.exists(ARQUIVO_CONFIG):
        return {}
    try:
        fernet = _fernet()
        if fernet is None:
            raise InvalidToken
        with open(ARQUIVO_CONFIG, "rb") as f:
            return json.loads(fernet.decrypt(f.read()).decode("utf-8"))
    except (InvalidToken, ValueError, OSError) as erro:
        # Não volta {} aqui: isso liberaria de novo o primeiro acesso sem senha.
        raise ConfiguracaoIlegivel(
            "Não foi possível ler o config_nir.enc: a chave de criptografia "
            f"({VARIAVEL_CHAVE} ou .chave_config) não é a usada para salvá-lo."
        ) from erro


def _gravar(dados):
    token = _fernet(criar=True).encrypt(
        json.dumps(dados, ensure_ascii=False).encode("utf-8")
    )
    tmp = ARQUIVO_CONFIG + ".tmp"
    with open(tmp, "wb") as f:
        f.write(token)
    os.replace(tmp, ARQUIVO_CONFIG)


# ------------------------------------------------------------------ segredos gerados

def _ler_ou_gerar(caminho, gerar, modo):
    """Conteúdo do arquivo; se não existir, grava gerar() nele (só uma vez)."""
    try:
        with open(caminho, encoding="utf-8") as f:
            valor = f.read().strip()
        if valor:
            return valor
    except FileNotFoundError:
        pass
    valor = gerar()
    try:
        descritor = os.open(caminho, os.O_WRONLY | os.O_CREAT | os.O_EXCL, modo)
    except FileExistsError:
        # outro processo gravou ao mesmo tempo: vale o dele
        with open(caminho, encoding="utf-8") as f:
            return f.read().strip()
    with os.fdopen(descritor, "w", encoding="utf-8") as f:
        f.write(valor)
    return valor


def chave_sessao():
    """SECRET_KEY do Flask: a da variável de ambiente ou uma gerada e guardada."""
    return os.environ.get("SECRET_KEY") or _ler_ou_gerar(
        ARQUIVO_CHAVE_SESSAO, lambda: secrets.token_hex(32), 0o600
    )


def garantir_senha_banco_local():
    """Gera a senha do PostgreSQL do compose, se ainda não existir.

    Fica legível para o serviço db (que lê o arquivo com outro usuário); só os
    dois contêineres montam esse volume."""
    caminho = os.environ.get(VARIAVEL_SENHA_SISTEMA)
    if caminho:
        _ler_ou_gerar(caminho, lambda: secrets.token_urlsafe(24), 0o644)


def _senha_banco_local():
    caminho = os.environ.get(VARIAVEL_SENHA_SISTEMA)
    if not caminho:
        return ""
    try:
        with open(caminho, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def padroes(tipo):
    """Valores dos campos ainda não salvos (sistema: os do Docker, se houver)."""
    valores = {campo: PADROES[campo] for campo in CAMPOS[tipo]}
    if tipo == "sistema":
        for campo, variavel in VARIAVEIS_SISTEMA.items():
            valores[campo] = os.environ.get(variavel) or valores[campo]
        valores["password"] = _senha_banco_local()
    return valores


# ------------------------------------------------------------------ senha do admin

def admin_senha_hash():
    """Hash da senha do admin, ou None no primeiro acesso."""
    return _ler().get("admin_senha_hash")


def definir_admin_senha_hash(senha_hash):
    dados = _ler()
    dados["admin_senha_hash"] = senha_hash
    _gravar(dados)


# ------------------------------------------------------------------ conexões

def banco(tipo):
    """Configuração salva da conexão; sem nada salvo, os valores sugeridos."""
    salvo = _ler().get(tipo) or {}
    base = {c: PADROES[c] for c in CAMPOS[tipo]} if salvo else padroes(tipo)
    return {campo: str(salvo.get(campo) or base[campo]) for campo in CAMPOS[tipo]}


def senha_automatica(tipo):
    """Senha ainda não salva, vinda da gerada para o PostgreSQL do compose."""
    try:
        return not _ler().get(tipo) and bool(padroes(tipo)["password"])
    except ConfiguracaoIlegivel:
        return False


def configurado(tipo):
    """Conexão salva pelo admin (os valores sugeridos sozinhos não contam)."""
    try:
        salvo = _ler().get(tipo) or {}
    except ConfiguracaoIlegivel:
        return False
    return all(salvo.get(c) for c in ("host", "port", "dbname", "user"))


def mesclar(tipo, enviados):
    """Campos vindos da tela; senha em branco mantém a senha salva."""
    cfg = {campo: str(enviados.get(campo) or "").strip() for campo in CAMPOS[tipo]}
    if not cfg["password"]:
        cfg["password"] = banco(tipo)["password"]
    if tipo == "hospital" and not cfg["schema"]:
        cfg["schema"] = PADROES["schema"]
    return cfg


def validar(tipo, cfg):
    """Lista de mensagens de erro (vazia se estiver tudo certo)."""
    erros = []
    for campo, nome in (("host", "Servidor"), ("port", "Porta"),
                        ("dbname", "Banco"), ("user", "Usuário")):
        if not cfg.get(campo):
            erros.append(f"{nome} é obrigatório.")
    porta = cfg.get("port", "")
    if porta and (not porta.isdigit() or not 1 <= int(porta) <= 65535):
        erros.append("Porta deve ser um número entre 1 e 65535.")
    if tipo == "hospital" and not _SCHEMA_VALIDO.match(cfg.get("schema", "")):
        erros.append('Schema deve ter só letras, números e "_" (sem começar com número).')
    return erros


def salvar_banco(tipo, cfg):
    dados = _ler()
    dados[tipo] = {campo: cfg[campo] for campo in CAMPOS[tipo]}
    _gravar(dados)


def conectar(tipo, cfg=None, **extras):
    if cfg is None:
        if not configurado(tipo):
            nome = "base hospitalar" if tipo == "hospital" else "banco do sistema"
            raise ConfiguracaoAusente(
                f"A conexão com a {nome} ainda não foi configurada."
            )
        cfg = banco(tipo)

    parametros = {campo: cfg[campo] for campo in ("host", "port", "dbname", "user", "password")}
    if tipo == "hospital":
        # as consultas não fixam schema; vale o search_path da conexão
        parametros["options"] = f"-c search_path={cfg['schema']}"
    parametros.update(extras)
    return psycopg.connect(**parametros, row_factory=dict_row)


def _conectar_manutencao(cfg):
    return conectar(
        "sistema", {**cfg, "dbname": BANCO_MANUTENCAO},
        connect_timeout=5, autocommit=True,
    )


def _banco_inexistente(cfg):
    """O servidor responde, mas o banco do sistema não existe: o que dá para fazer.

    None se o problema é outro (servidor fora, senha errada...). Confere no
    catálogo, não pela mensagem de erro, que muda com o idioma do servidor."""
    try:
        conn = _conectar_manutencao(cfg)
    except psycopg.Error:
        return None
    with conn:
        if conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", (cfg["dbname"],)
        ).fetchone():
            return None
        info = conn.execute(
            """
            SELECT version() AS versao, current_user AS usuario,
                   (SELECT rolcreatedb OR rolsuper FROM pg_roles
                    WHERE rolname = current_user) AS pode
            """
        ).fetchone()

    pode = bool(info["pode"])
    resultado = {
        "ok": pode,
        "versao": info["versao"].split(" on ")[0],
        "usuario": info["usuario"],
        "banco_existe": False,
        "schema_existe": False,
        "pode_criar": pode,
    }
    if not pode:
        resultado["erro"] = (
            f"O banco {cfg['dbname']} não existe e o usuário "
            f"{info['usuario']} não pode criá-lo."
        )
        resultado["sql_banco"] = sql_criar_banco(cfg["dbname"], info["usuario"])
    return resultado


def criar_banco(cfg):
    """CREATE DATABASE do banco do sistema (fora de transação, como exige)."""
    with _conectar_manutencao(cfg) as conn:
        conn.execute(
            sql.SQL("CREATE DATABASE {}").format(sql.Identifier(cfg["dbname"]))
        )


def testar(tipo, cfg):
    """Tenta conectar com os dados informados e confere o que o NIR precisa."""
    try:
        conn = conectar(tipo, cfg, connect_timeout=5)
    except psycopg.Error as erro:
        if tipo == "sistema":
            sem_banco = _banco_inexistente(cfg)
            if sem_banco:
                return sem_banco
        return {"ok": False, "erro": mensagem_erro(erro)}

    if tipo == "hospital":
        # cada leitura na sua transação: uma tabela sem permissão não
        # esconde o resultado das outras
        conn.autocommit = True

    try:
        with conn:
            info = conn.execute(
                "SELECT version() AS versao, current_user AS usuario"
            ).fetchone()
            resultado = {
                "ok": True,
                "versao": info["versao"].split(" on ")[0],
                "usuario": info["usuario"],
                "banco_existe": True,
            }

            if tipo == "hospital":
                _testar_hospital(conn, cfg, resultado)
            else:
                schema = conn.execute(
                    """
                    SELECT has_schema_privilege(current_user, oid, 'CREATE') AS pode
                    FROM pg_namespace WHERE nspname = %s
                    """,
                    (SCHEMA_SISTEMA,),
                ).fetchone()
                resultado["schema_existe"] = schema is not None
                if schema is not None:
                    resultado["pode_criar"] = bool(schema["pode"])
                else:
                    resultado["pode_criar"] = bool(conn.execute(
                        """
                        SELECT has_database_privilege(
                            current_user, current_database(), 'CREATE') AS pode
                        """
                    ).fetchone()["pode"])
                resultado["sql_schema"] = sql_criar_schema(info["usuario"])
    except psycopg.Error as erro:
        return {"ok": False, "erro": mensagem_erro(erro)}

    return resultado


def _testar_hospital(conn, cfg, resultado):
    """Lê de verdade cada tabela e roda as consultas do painel.

    Conectar não basta: um usuário sem permissão de leitura (SELECT) conecta,
    mas todas as consultas falham e o painel fica sem dados. A conexão só é
    dada como ok (e só pode ser salva) se tudo aqui funcionar."""
    import consultas   # aqui dentro: consultas não depende deste módulo

    schema = cfg["schema"]
    conn.execute(f"SET statement_timeout = '{TEMPO_LIMITE_TESTE}'")

    tabelas = []
    for tabela in TABELAS_HOSPITAL:
        try:
            conn.execute(
                sql.SQL("SELECT 1 FROM {}.{} LIMIT 1").format(
                    sql.Identifier(schema), sql.Identifier(tabela))
            ).fetchall()
            tabelas.append({"tabela": tabela, "ok": True})
        except psycopg.Error as erro:
            tabelas.append({"tabela": tabela, "ok": False, "erro": mensagem_erro(erro)})
    resultado["tabelas"] = tabelas

    sem_leitura = [t["tabela"] for t in tabelas if not t["ok"]]
    if sem_leitura:
        resultado["ok"] = False
        resultado["erro"] = (
            f"Conectou como {resultado['usuario']}, mas não consegue ler "
            f"{len(sem_leitura)} de {len(tabelas)} tabelas: o painel e os "
            "relatórios ficariam sem dados."
        )
        resultado["sql_permissao"] = sql_permissao_leitura(
            schema, sem_leitura, resultado["usuario"])
        return

    # As tabelas abrem: confere as consultas do painel, com as mesmas regras.
    relatorio = consultas.preparar_relatorio(conn)
    resultado["sem_cancelamento"] = not relatorio.tem_cancelamento
    parametros = {"limite": 1, "clinica": None, "leito": None}
    resultado["consultas"] = []
    for nome, texto in (
        ("Relatórios de alta do painel", relatorio.sql(consultas.SQL_RELATORIOS_ALTA)),
        ("Altas efetivadas do painel", consultas.SQL_ALTAS_EFETIVADAS),
    ):
        try:
            linhas = conn.execute(texto, parametros).fetchall()
            resultado["consultas"].append({
                "nome": nome, "ok": True,
                "total": int(linhas[0]["total"]) if linhas else 0,
            })
        except psycopg.Error as erro:
            resultado["consultas"].append(
                {"nome": nome, "ok": False, "erro": mensagem_erro(erro)})

    if not all(c["ok"] for c in resultado["consultas"]):
        resultado["ok"] = False
        resultado["erro"] = (
            "As tabelas abrem, mas as consultas do painel falharam "
            "(veja abaixo)."
        )


def sql_permissao_leitura(schema, tabelas, usuario):
    """GRANT para um administrador do PostgreSQL liberar a leitura."""
    nomes = ", ".join(f"{_identificador(schema)}.{_identificador(t)}" for t in tabelas)
    dono = _identificador(usuario)
    return "\n".join((
        f"GRANT USAGE ON SCHEMA {_identificador(schema)} TO {dono};",
        f"GRANT SELECT ON {nomes} TO {dono};",
    ))


def _identificador(nome):
    # entre aspas: o nome pode ter maiúsculas, hífen, ponto etc.
    return '"' + nome.replace('"', '""') + '"'


def sql_criar_schema(usuario):
    """SQL para um administrador do PostgreSQL criar o schema do NIR."""
    return (f"CREATE SCHEMA IF NOT EXISTS {SCHEMA_SISTEMA} "
            f"AUTHORIZATION {_identificador(usuario)};")


def sql_criar_banco(banco, usuario):
    """SQL para um administrador do PostgreSQL criar o banco do sistema."""
    return f"CREATE DATABASE {_identificador(banco)} OWNER {_identificador(usuario)};"


def mensagem_erro(erro):
    msg = str(erro).strip()
    return msg.splitlines()[0] if msg else "Falha ao conectar."
