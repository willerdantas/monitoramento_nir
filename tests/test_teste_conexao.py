"""Teste de conexão do banco hospitalar: lê cada tabela e roda o painel (sem banco)."""

import psycopg

import config_nir
from conftest import entrar_como, token_csrf

CFG = {"host": "h", "port": "5432", "dbname": "d", "user": "u",
       "password": "p", "schema": "public"}


class _Cursor:
    def __init__(self, linhas):
        self.linhas = linhas

    def __iter__(self):
        return iter(self.linhas)

    def fetchone(self):
        return self.linhas[0] if self.linhas else None

    def fetchall(self):
        return self.linhas


class _ConexaoHospital:
    """Finge o PostgreSQL: `negadas` são tabelas sem SELECT para o usuário."""

    def __init__(self, negadas=(), consulta_falha=False, total=3):
        self.negadas = set(negadas)
        self.consulta_falha = consulta_falha
        self.total = total
        self.autocommit = False

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, texto, parametros=None):
        if not isinstance(texto, str):
            texto = texto.as_string(None)
        if "version()" in texto:
            return _Cursor([{"versao": "PostgreSQL 15.4 on x86_64", "usuario": "leitor"}])
        if texto.startswith("SET "):
            return _Cursor([])
        if "information_schema.columns" in texto:
            return _Cursor([{"column_name": "dat_cadastro",
                             "data_type": "timestamp without time zone"},
                            {"column_name": "dat_cancelamento",
                             "data_type": "timestamp without time zone"}])
        if texto.startswith("SELECT 1 FROM"):
            tabela = texto.rsplit(".", 1)[1].split()[0].strip('"')
            if tabela in self.negadas:
                raise psycopg.errors.InsufficientPrivilege(
                    f"permission denied for table {tabela}")
            return _Cursor([])
        if self.consulta_falha:
            raise psycopg.errors.UndefinedColumn("column x does not exist")
        return _Cursor([{"total": self.total}] if self.total else [])


def _usar(monkeypatch, conexao):
    monkeypatch.setattr(config_nir, "conectar", lambda *a, **k: conexao)


def test_usuario_sem_select_nao_passa_no_teste(monkeypatch):
    # Antes: conectava, achava as tabelas no catálogo e dizia "ok",
    # mas o painel ficava sem dados.
    conexao = _ConexaoHospital(negadas={"t_internacao_alta", "t_leito_interditado"})
    _usar(monkeypatch, conexao)

    r = config_nir.testar("hospital", CFG)

    assert r["ok"] is False
    assert conexao.autocommit is True          # uma falha não aborta as outras
    assert f"2 de {len(config_nir.TABELAS_HOSPITAL)} tabelas" in r["erro"]
    falhas = {t["tabela"] for t in r["tabelas"] if not t["ok"]}
    assert falhas == {"t_internacao_alta", "t_leito_interditado"}
    assert len(r["tabelas"]) == len(config_nir.TABELAS_HOSPITAL)
    assert '"public"."t_internacao_alta"' in r["sql_permissao"]
    assert 'TO "leitor"' in r["sql_permissao"]
    assert "consultas" not in r


def test_consulta_do_painel_com_erro_nao_passa(monkeypatch):
    _usar(monkeypatch, _ConexaoHospital(consulta_falha=True))
    r = config_nir.testar("hospital", CFG)

    assert r["ok"] is False
    assert all(t["ok"] for t in r["tabelas"])
    assert [c["ok"] for c in r["consultas"]] == [False, False]


def test_tudo_lido_mostra_os_totais(monkeypatch):
    _usar(monkeypatch, _ConexaoHospital(total=7))
    r = config_nir.testar("hospital", CFG)

    assert r["ok"] is True
    assert r["usuario"] == "leitor"
    assert all(t["ok"] for t in r["tabelas"])
    assert [c["total"] for c in r["consultas"]] == [7, 7]
    assert r["sem_cancelamento"] is False


def test_painel_vazio_tambem_e_ok(monkeypatch):
    _usar(monkeypatch, _ConexaoHospital(total=0))
    r = config_nir.testar("hospital", CFG)
    assert r["ok"] is True
    assert [c["total"] for c in r["consultas"]] == [0, 0]


def test_salvar_recusa_usuario_sem_leitura(cliente, monkeypatch):
    _usar(monkeypatch, _ConexaoHospital(negadas={"t_leito"}))
    salvos = []
    monkeypatch.setattr(config_nir, "salvar_banco", lambda *a: salvos.append(a))

    token = token_csrf(cliente)      # antes de entrar: logado, /login redireciona
    entrar_como(cliente)
    with cliente.session_transaction() as sessao:
        sessao["csrf"] = token
    resposta = cliente.post("/configuracao/salvar", json={"tipo": "hospital", **CFG},
                            headers={"X-CSRF-Token": token}).get_json()

    assert resposta["ok"] is False
    assert resposta["sql_permissao"]
    assert salvos == []


def test_sql_de_permissao():
    assert config_nir.sql_permissao_leitura("public", ["t_leito", "t_clinica"], "nir") == (
        'GRANT USAGE ON SCHEMA "public" TO "nir";\n'
        'GRANT SELECT ON "public"."t_leito", "public"."t_clinica" TO "nir";'
    )
