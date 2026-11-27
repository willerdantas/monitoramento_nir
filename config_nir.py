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
"""

import json
import os
import re

import psycopg
from cryptography.fernet import Fernet, InvalidToken
from psycopg.rows import dict_row

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DADOS_DIR = os.getenv("NIR_DADOS_DIR") or BASE_DIR
ARQUIVO_CONFIG = os.path.join(DADOS_DIR, "config_nir.enc")
ARQUIVO_CHAVE = os.path.join(DADOS_DIR, ".chave_config")
VARIAVEL_CHAVE = "NIR_CHAVE_CONFIG"

SCHEMA_SISTEMA = "painel_nir"
TIPOS = ("hospital", "sistema")
CAMPOS = {
    "hospital": ("host", "port", "dbname", "user", "password", "schema"),
    "sistema": ("host", "port", "dbname", "user", "password"),
}
PADROES = {"host": "", "port": "5432", "dbname": "", "user": "",
           "password": "", "schema": "public"}

# Tabelas da base hospitalar que o NIR consulta (app.py: painel, dashboard e relatórios).
TABELAS_HOSPITAL = (
    "t_destino", "t_internacao", "t_internacao_alta", "t_internacao_leito",
    "t_leito_interditado", "t_paciente",
)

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
    """Configuração salva da conexão (com os padrões nos campos vazios)."""
    salvo = _ler().get(tipo) or {}
    return {campo: str(salvo.get(campo) or PADROES[campo]) for campo in CAMPOS[tipo]}


def configurado(tipo):
    try:
        cfg = banco(tipo)
    except ConfiguracaoIlegivel:
        return False
    return all(cfg[c] for c in ("host", "port", "dbname", "user"))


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


def testar(tipo, cfg):
    """Tenta conectar com os dados informados e confere o que o NIR precisa."""
    try:
        conn = conectar(tipo, cfg, connect_timeout=5)
    except psycopg.Error as erro:
        return {"ok": False, "erro": mensagem_erro(erro)}

    try:
        with conn:
            info = conn.execute(
                "SELECT version() AS versao, current_user AS usuario"
            ).fetchone()
            resultado = {
                "ok": True,
                "versao": info["versao"].split(" on ")[0],
                "usuario": info["usuario"],
            }

            if tipo == "hospital":
                encontradas = {
                    r["relname"] for r in conn.execute(
                        """
                        SELECT c.relname
                        FROM pg_class c
                        JOIN pg_namespace n ON n.oid = c.relnamespace
                        WHERE n.nspname = %s
                          AND c.relkind IN ('r', 'v', 'm', 'p', 'f')
                          AND c.relname = ANY(%s)
                        """,
                        (cfg["schema"], list(TABELAS_HOSPITAL)),
                    )
                }
                resultado["tabelas_faltando"] = [
                    t for t in TABELAS_HOSPITAL if t not in encontradas
                ]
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


def sql_criar_schema(usuario):
    """SQL para um administrador do PostgreSQL criar o schema do NIR."""
    # usuário entre aspas: o nome pode ter maiúsculas, hífen, ponto etc.
    dono = '"' + usuario.replace('"', '""') + '"'
    return f"CREATE SCHEMA IF NOT EXISTS {SCHEMA_SISTEMA} AUTHORIZATION {dono};"


def mensagem_erro(erro):
    msg = str(erro).strip()
    return msg.splitlines()[0] if msg else "Falha ao conectar."
