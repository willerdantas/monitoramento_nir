"""Regras das consultas SQL e cálculos da tela de Relatórios (sem banco)."""

from datetime import datetime

import app as app_nir
import config_nir
import consultas


def test_leito_interditado_so_sai_da_situacao_atual():
    for sql in (consultas.SQL_RELATORIOS_ALTA, consultas.SQL_ALTAS_EFETIVADAS):
        assert consultas.LEITO_NAO_INTERDITADO in sql
    # o histórico (dashboard e tempos médios) continua contando o leito
    for sql in (consultas.SQL_TEMPOS_ALTA, consultas.SQL_ALTAS_POR_DIA,
                consultas.SQL_RELATORIOS_POR_DIA):
        assert consultas.LEITO_NAO_INTERDITADO not in sql


def test_relatorio_cancelado_nao_vale_em_nenhuma_consulta():
    # painel/pendências, dashboard, tempos médios e altas sem nova ocupação
    for sql in (consultas.SQL_RELATORIOS_ALTA, consultas.SQL_RELATORIOS_POR_DIA,
                consultas.CTE_RELATORIO, consultas.SQL_RELATORIO_DAS_INTERNACOES):
        assert consultas.MARCADOR_CANCELAMENTO in sql
    # toda consulta que lê t_internacao_alta passa pelo filtro
    for nome in dir(consultas):
        valor = getattr(consultas, nome)
        if isinstance(valor, str) and "FROM t_internacao_alta" in valor:
            assert consultas.MARCADOR_CANCELAMENTO in valor, nome


COLUNAS_COM_CANCELAMENTO = {"dat_cadastro": "timestamp without time zone",
                            "dat_cancelamento": "timestamp without time zone"}


def test_base_com_a_coluna_filtra_os_cancelados():
    relatorio = consultas.RelatorioAlta(COLUNAS_COM_CANCELAMENTO)
    sql = relatorio.sql(consultas.SQL_RELATORIOS_ALTA)
    assert "AND tia.dat_cancelamento IS NULL" in sql
    assert "MAX(tia.dat_cadastro::timestamp)" in sql
    assert "__" not in sql                     # nenhum marcador sobrando


def test_base_sem_a_coluna_nao_quebra_a_consulta():
    # Cópia da base sem dat_cancelamento: antes a consulta dava erro e o
    # painel mostrava "Nenhum registro disponível".
    relatorio = consultas.RelatorioAlta({"dat_cadastro": "timestamp without time zone"})
    for sql in (consultas.SQL_RELATORIOS_ALTA, consultas.SQL_RELATORIOS_POR_DIA,
                consultas.CTE_RELATORIO, consultas.SQL_RELATORIO_DAS_INTERNACOES):
        pronto = relatorio.sql(sql)
        assert "dat_cancelamento" not in pronto
        assert "__" not in pronto


def test_regras_comuns_do_painel():
    for sql in (consultas.SQL_RELATORIOS_ALTA, consultas.SQL_ALTAS_EFETIVADAS):
        assert consultas.LEITO_VALIDO in sql
        assert consultas.CLINICA_VALIDA in sql
        assert "isn_tipo_atendimento = 1" in sql
    assert "IN (1, 3, 4)" in consultas.SQL_ALTAS_EFETIVADAS


class _ConexaoFalsa:
    def __init__(self, colunas):
        self.colunas = colunas

    def execute(self, sql, *args):
        return [{"column_name": c, "data_type": t} for c, t in self.colunas]


def test_momento_do_relatorio_com_data_e_hora():
    conn = _ConexaoFalsa([("dat_cadastro", "date"), ("hor_cadastro", "character varying")])
    momento = consultas.momento_relatorio(conn)
    assert momento.startswith("MAX(CASE WHEN tia.hor_cadastro")


def test_momento_do_relatorio_ignora_nome_de_coluna_estranho():
    conn = _ConexaoFalsa([("dat; drop table x", "date"),
                          ("dat_emissao", "timestamp without time zone")])
    assert consultas.momento_relatorio(conn) == "MAX(tia.dat_emissao::timestamp)"


def test_momento_do_relatorio_sem_coluna_de_data():
    conn = _ConexaoFalsa([("isn_internacao", "numeric")])
    assert consultas.momento_relatorio(conn) == "NULL::timestamp"


def test_minutos_e_media():
    t0 = datetime(2026, 11, 25, 10, 0)
    assert app_nir.minutos_entre(t0, datetime(2026, 11, 25, 11, 30)) == 90
    assert app_nir.minutos_entre(t0, datetime(2026, 11, 25, 9, 0)) is None  # negativo
    assert app_nir.minutos_entre(None, t0) is None
    assert app_nir.tempo_medio([30, None, 60]) == {"media_minutos": 45.0, "quantidade": 2}
    assert app_nir.tempo_medio([]) == {"media_minutos": None, "quantidade": 0}


def test_linhas_das_pendencias_mostram_enfermaria_ponto_leito():
    linha = {"isn_internacao": 7, "prontuario": "1", "clinica": "UNIDADE G",
             "enfermaria": "403", "leito": "02", "data_hora": datetime(2026, 11, 25, 8, 5)}
    assert app_nir.linha_nao_efetivada(linha)["leito"] == "403.02"
    assert app_nir.linha_sem_ocupacao(linha, None)["leito"] == "403.02"
    assert app_nir.leito_exibido({**linha, "enfermaria": None}) == "02"


def test_sql_sugerido_do_schema_poe_o_usuario_entre_aspas():
    assert (config_nir.sql_criar_schema('nir-app"x')
            == 'CREATE SCHEMA IF NOT EXISTS painel_nir AUTHORIZATION "nir-app""x";')
