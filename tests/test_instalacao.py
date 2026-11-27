"""Instalação num servidor novo: sem .env, configuração no primeiro acesso,
criação do banco do sistema ao salvar (sem banco de verdade)."""

import os

import psycopg
import pytest

import app as app_nir
import config_nir
from conftest import entrar_como, token_csrf


@pytest.fixture
def docker(monkeypatch, tmp_path):
    """Variáveis que o docker-compose.yml passa para o contêiner do NIR."""
    arquivo = tmp_path / "senha_banco"
    monkeypatch.setenv("NIR_SISTEMA_HOST", "db")
    monkeypatch.setenv("NIR_SISTEMA_PORTA", "5432")
    monkeypatch.setenv("NIR_SISTEMA_BANCO", "nir")
    monkeypatch.setenv("NIR_SISTEMA_USUARIO", "nir")
    monkeypatch.setenv("NIR_SISTEMA_SENHA_ARQUIVO", str(arquivo))
    return arquivo


def test_chave_de_sessao_gerada_sem_secret_key(monkeypatch, tmp_path):
    monkeypatch.delenv("SECRET_KEY")
    monkeypatch.setattr(config_nir, "ARQUIVO_CHAVE_SESSAO", str(tmp_path / ".chave_sessao"))

    chave = config_nir.chave_sessao()
    assert len(chave) == 64
    # a mesma depois de reiniciar (as sessões abertas continuam valendo)
    assert config_nir.chave_sessao() == chave


def test_senha_do_postgres_gerada_uma_vez(docker):
    config_nir.garantir_senha_banco_local()
    senha = docker.read_text()
    assert len(senha) >= 24
    config_nir.garantir_senha_banco_local()
    assert docker.read_text() == senha
    # o serviço db lê o arquivo com outro usuário
    if os.name != "nt":
        assert docker.stat().st_mode & 0o044


def test_sem_docker_nao_gera_senha(monkeypatch):
    monkeypatch.delenv("NIR_SISTEMA_SENHA_ARQUIVO", raising=False)
    config_nir.garantir_senha_banco_local()          # não faz nada, sem erro
    assert config_nir.padroes("sistema")["password"] == ""


def test_conexao_do_sistema_vem_preenchida_mas_nao_vale_antes_de_salvar(docker):
    config_nir.garantir_senha_banco_local()
    cfg = config_nir.banco("sistema")

    assert (cfg["host"], cfg["port"], cfg["dbname"], cfg["user"]) == ("db", "5432", "nir", "nir")
    assert cfg["password"] == docker.read_text()
    assert config_nir.senha_automatica("sistema")
    # só depois que o admin salva: o primeiro acesso ainda leva à Configuração
    assert not config_nir.configurado("sistema")

    config_nir.salvar_banco("sistema", cfg)
    assert config_nir.configurado("sistema")
    assert not config_nir.senha_automatica("sistema")


def test_senha_em_branco_na_tela_usa_a_gerada(docker):
    config_nir.garantir_senha_banco_local()
    cfg = config_nir.mesclar("sistema", {"host": "db", "port": "5432", "dbname": "nir",
                                         "user": "nir", "password": ""})
    assert cfg["password"] == docker.read_text()


def test_tela_de_configuracao_mostra_os_valores_do_docker(cliente, docker):
    config_nir.garantir_senha_banco_local()
    entrar_como(cliente)
    pagina = cliente.get("/configuracao").get_data(as_text=True)
    assert 'id="sistema-host" name="host" value="db"' in pagina
    assert "Senha gerada na instalação" in pagina
    assert docker.read_text() not in pagina        # a senha nunca vai para a tela


class _ConexaoManutencao:
    """Conexão falsa ao banco "postgres" do servidor."""

    def __init__(self, existe, pode):
        self.respostas = iter([
            {"?column?": 1} if existe else None,
            {"versao": "PostgreSQL 16.4 on x86_64", "usuario": "nir", "pode": pode},
        ])

    def __enter__(self):
        return self

    def __exit__(self, *erro):
        return False

    def execute(self, comando, *args):
        return self

    def fetchone(self):
        return next(self.respostas)


def _servidor_sem_o_banco(monkeypatch, pode=True):
    def conectar(tipo, cfg=None, **extras):
        if cfg["dbname"] == config_nir.BANCO_MANUTENCAO:
            return _ConexaoManutencao(existe=False, pode=pode)
        raise psycopg.OperationalError(f'database "{cfg["dbname"]}" does not exist')

    monkeypatch.setattr(config_nir, "conectar", conectar)


CFG = {"host": "db", "port": "5432", "dbname": "nir", "user": "nir", "password": "x"}


def test_testar_banco_inexistente_que_pode_ser_criado(monkeypatch):
    _servidor_sem_o_banco(monkeypatch)
    r = config_nir.testar("sistema", CFG)
    assert r["ok"] and r["banco_existe"] is False and r["pode_criar"]


def test_testar_banco_inexistente_sem_permissao(monkeypatch):
    _servidor_sem_o_banco(monkeypatch, pode=False)
    r = config_nir.testar("sistema", CFG)
    assert not r["ok"]
    assert r["sql_banco"] == 'CREATE DATABASE "nir" OWNER "nir";'


def test_servidor_fora_continua_sendo_erro(monkeypatch):
    def conectar(*args, **kwargs):
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr(config_nir, "conectar", conectar)
    assert config_nir.testar("sistema", CFG) == {"ok": False, "erro": "connection refused"}


def _salvar(cliente):
    token = token_csrf(cliente)      # antes de entrar: logado, /login redireciona
    entrar_como(cliente)
    with cliente.session_transaction() as sessao:
        sessao["csrf"] = token       # entrar_como recria a sessão
    return cliente.post("/configuracao/salvar", json={"tipo": "sistema", **CFG},
                        headers={"X-CSRF-Token": token}).get_json()


def _banco_a_criar(monkeypatch):
    monkeypatch.setattr(config_nir, "testar", lambda tipo, cfg: {
        "ok": True, "banco_existe": False, "schema_existe": False, "pode_criar": True})


def test_salvar_cria_banco_schema_e_tabelas(cliente, monkeypatch):
    feito = []
    _banco_a_criar(monkeypatch)
    monkeypatch.setattr(config_nir, "criar_banco", lambda cfg: feito.append("banco"))
    monkeypatch.setattr(app_nir, "inicializar_banco", lambda cfg: feito.append("tabelas"))

    r = _salvar(cliente)
    assert feito == ["banco", "tabelas"]
    assert r["banco_criado"] and r["schema_criado"]
    assert config_nir.configurado("sistema")


def test_falha_ao_criar_nao_salva(cliente, monkeypatch):
    _banco_a_criar(monkeypatch)

    def falha(cfg):
        raise psycopg.errors.InsufficientPrivilege("permission denied to create database")

    monkeypatch.setattr(config_nir, "criar_banco", falha)
    r = _salvar(cliente)
    assert not r["ok"] and "permission denied" in r["erro"]
    assert not config_nir.configurado("sistema")


def test_subida_sem_configuracao(monkeypatch, docker):
    iniciadas = []
    monkeypatch.setattr(app_nir, "_preparar_banco_sistema", lambda: iniciadas.append(1))
    app_nir.iniciar()

    assert docker.exists()          # senha do db pronta antes de ele subir
    assert iniciadas == []          # nada configurado: não tenta preparar o banco


def test_subida_configurada_prepara_o_banco_em_segundo_plano(monkeypatch):
    config_nir.salvar_banco("sistema", CFG)
    tentativas = []

    def indisponivel():
        tentativas.append(1)
        if len(tentativas) < 3:
            raise psycopg.OperationalError("the database system is starting up")

    monkeypatch.setattr(app_nir, "inicializar_banco", indisponivel)
    monkeypatch.setattr(app_nir, "ESPERA_INICIO", 0)
    app_nir._preparar_banco_sistema()
    assert len(tentativas) == 3
