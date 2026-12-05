"""
consultas.py

Consultas SQL do NIR na base hospitalar (somente leitura) e as regras que
elas aplicam: só internações (isn_tipo_atendimento = 1), clínicas do painel,
sem leitos extras, desativados ou interditados (na situação atual).

O painel de chamadas e as listas de pendências de Relatórios usam as mesmas
consultas (SQL_RELATORIOS_ALTA e SQL_ALTAS_EFETIVADAS); o dashboard e os
tempos médios usam as do histórico, com período.
"""

import re


# Painel de chamadas: só internações (isn_tipo_atendimento = 1), mais recentes
# primeiro. O total real vem em COUNT(*) OVER (), calculado antes do LIMIT.
LIMITE_PAINEL = 200

# As horas em t_internacao_leito são texto ("14:35"); só vira horário o que
# tiver formato válido, senão fica a data à meia-noite (e nunca dá erro).
def _momento(data, hora):
    return (
        f"CASE WHEN {hora}::text ~ '^([01]?[0-9]|2[0-3]):[0-5][0-9]' "
        f"THEN {data} + substring({hora}::text from '^[0-9]{{1,2}}:[0-9]{{2}}')::time "
        f"ELSE {data}::timestamp END"
    )


MOMENTO_ALTA = (
    f"COALESCE({_momento('mov.dat_alta_info', 'mov.hor_alta_info')}, "
    f"{_momento('mov.dat_alta', 'mov.hor_alta')})"
)

# Data/hora do relatório de alta. As colunas de t_internacao_alta não são
# conhecidas de antemão: momento_relatorio() procura no banco, nesta ordem,
# uma coluna dat_<sufixo> (com hor_<sufixo>, se houver); sem nenhuma delas,
# usa a primeira coluna de data da tabela.
SUFIXOS_DATA_RELATORIO = (
    "cadastro", "inclusao", "registro", "relatorio", "emissao",
    "alta_info", "alta",
)
MARCADOR_MOMENTO_RELATORIO = "__MOMENTO_RELATORIO__"
_NOME_COLUNA = re.compile(r"^[a-z_][a-z0-9_]*$")


def colunas_relatorio(conn):
    """{coluna: tipo} de t_internacao_alta neste banco."""
    return {
        r["column_name"]: r["data_type"]
        for r in conn.execute(
            """
            SELECT column_name, data_type
            FROM information_schema.columns
            WHERE table_schema = current_schema()
              AND table_name = 't_internacao_alta'
            ORDER BY ordinal_position
            """
        )
        # os nomes vão direto no SQL: só os que são identificadores simples
        if _NOME_COLUNA.match(r["column_name"])
    }


def _expressao_momento(colunas):
    """Expressão SQL (alias tia) com a data/hora do relatório de alta."""
    datas = [
        nome for nome, tipo in colunas.items()
        if tipo == "date" or tipo.startswith("timestamp")
    ]

    for sufixo in SUFIXOS_DATA_RELATORIO:
        data, hora = f"dat_{sufixo}", f"hor_{sufixo}"
        if data in datas:
            if colunas[data] == "date" and hora in colunas:
                return f"MAX({_momento('tia.' + data, 'tia.' + hora)})"
            return f"MAX(tia.{data}::timestamp)"

    if datas:
        return f"MAX(tia.{datas[0]}::timestamp)"
    return "NULL::timestamp"


# Relatório de alta cancelado (dat_cancelamento preenchido) não vale em lugar
# nenhum: sai do painel e dos relatórios. Vale o último relatório não
# cancelado da internação; se todos foram cancelados, ela não tem relatório.
# Cópias da base sem essa coluna não quebram as consultas: lá não há o que
# filtrar (ver RelatorioAlta).
COLUNA_CANCELAMENTO = "dat_cancelamento"
RELATORIO_NAO_CANCELADO = f"tia.{COLUNA_CANCELAMENTO} IS NULL"
MARCADOR_CANCELAMENTO = "__RELATORIO_NAO_CANCELADO__"


class RelatorioAlta:
    """Como ler t_internacao_alta neste banco (as colunas variam entre cópias).

    sql() troca os marcadores das consultas pela data/hora do relatório e pelo
    filtro de cancelados."""

    def __init__(self, colunas):
        self.momento = _expressao_momento(colunas)
        # sem coluna de data não há como saber quando houve o relatório
        self.disponivel = self.momento != "NULL::timestamp"
        self.tem_cancelamento = COLUNA_CANCELAMENTO in colunas

    def sql(self, texto):
        filtro = RELATORIO_NAO_CANCELADO if self.tem_cancelamento else "TRUE"
        return (texto.replace(MARCADOR_MOMENTO_RELATORIO, self.momento)
                .replace(MARCADOR_CANCELAMENTO, filtro))


def preparar_relatorio(conn):
    return RelatorioAlta(colunas_relatorio(conn))


def momento_relatorio(conn):
    """Só a expressão da data/hora do relatório (ver RelatorioAlta)."""
    return preparar_relatorio(conn).momento

# Clínicas exibidas no painel (t_clinica.isn_clinica, alias tc).
CLINICAS_PAINEL = (
    15, 17, 18, 20, 21, 22, 23, 24, 34, 35,
    36, 37, 38, 42, 44, 46, 50, 52, 53, 54,
)
CLINICA_VALIDA = (
    f"tc.isn_clinica IN ({', '.join(str(int(c)) for c in CLINICAS_PAINEL)})"
)

# Leito como aparece nas telas: "enfermaria.leito" (ex.: 403.02), com t_leito
# (alias tl) e t_enfermaria (alias te). A voz do painel chama só o leito.
LEITO_COM_ENFERMARIA = (
    "CONCAT_WS('.', NULLIF(TRIM(te.dsc_enfermaria), ''), TRIM(tl.dsc_leito))"
)

# Leitos que não entram no painel: os extras (flg_extra = 'S') e os
# desativados (flg_ativo = 'N') de t_leito (alias tl).
LEITO_VALIDO = (
    "COALESCE(tl.flg_extra, 'N') <> 'S' "
    "AND COALESCE(tl.flg_ativo, 'S') <> 'N'"
)

# Leito interditado: interdição em t_leito_interditado ainda sem liberação.
# Some das listas do painel enquanto estiver interditado; liberado, volta e é
# chamado de novo (painel.js). Só vale para a situação atual, não para o
# histórico do dashboard e dos tempos médios.
LEITO_NAO_INTERDITADO = (
    "NOT EXISTS (SELECT 1 FROM t_leito_interditado li "
    "WHERE li.isn_leito = tl.isn_leito AND li.dat_liberacao IS NULL)"
)

# Paciente ainda no leito: movimento aberto (sem alta e sem destino). Qualquer
# saída do leito tira o relatório da lista: alta efetivada (1, 3, 4, que passa
# para SQL_ALTAS_EFETIVADAS), transferência, mudança de leito/enfermaria etc.
MOVIMENTO_ABERTO = "(m.dat_alta IS NULL AND m.dat_alta_info IS NULL AND m.isn_destino IS NULL)"

# As duas listas de pendências abaixo são a mesma fonte para o painel e para a
# tela de Relatórios ("altas não efetivadas" e "altas efetivadas sem nova
# ocupação"): situação atual, sem recorte de data. Clínica e leito são filtros
# opcionais (NULL no painel); o prontuário é retirado antes de ir para o
# painel, que é público.
def _filtro_clinica_leito(alias):
    return (
        f"AND (%(clinica)s::int IS NULL OR {alias}.isn_clinica = %(clinica)s::int) "
        f"AND (%(leito)s::int IS NULL OR {alias}.isn_leito = %(leito)s::int)"
    )


# Relatório de alta = internação com registro em t_internacao_alta cujo
# movimento atual (o último em t_internacao_leito) ainda está aberto.
SQL_RELATORIOS_ALTA = f"""
    WITH relatorio AS (
        SELECT tia.isn_internacao, {MARCADOR_MOMENTO_RELATORIO} AS data_hora
        FROM t_internacao_alta tia
        JOIN t_internacao ti ON ti.isn_internacao = tia.isn_internacao
        WHERE ti.isn_tipo_atendimento = 1
          AND {MARCADOR_CANCELAMENTO}
        GROUP BY tia.isn_internacao
    ),
    mov_atual AS (
        SELECT mov.isn_internacao, MAX(mov.isn_internacao_leito) AS isn_internacao_leito
        FROM t_internacao_leito mov
        JOIN relatorio r ON r.isn_internacao = mov.isn_internacao
        GROUP BY mov.isn_internacao
    )
    SELECT
        r.isn_internacao,
        TRIM(tp.num_prontuario) AS prontuario,
        tc.dsc_clinica AS clinica,
        TRIM(te.dsc_enfermaria) AS enfermaria,
        TRIM(tl.dsc_leito) AS leito,
        r.data_hora,
        COUNT(*) OVER () AS total
    FROM relatorio r
    JOIN mov_atual ma ON ma.isn_internacao = r.isn_internacao
    JOIN t_internacao_leito m ON m.isn_internacao_leito = ma.isn_internacao_leito
    JOIN t_internacao tin ON tin.isn_internacao = r.isn_internacao
    LEFT JOIN t_paciente tp ON tp.isn_paciente = tin.isn_paciente
    LEFT JOIN t_clinica tc ON tc.isn_clinica = m.isn_clinica
    LEFT JOIN t_leito tl ON tl.isn_leito = m.isn_leito
    LEFT JOIN t_enfermaria te ON te.isn_enfermaria = tl.isn_enfermaria
    WHERE {MOVIMENTO_ABERTO}
      AND {LEITO_VALIDO}
      AND {LEITO_NAO_INTERDITADO}
      AND {CLINICA_VALIDA}
      {_filtro_clinica_leito("m")}
    ORDER BY r.data_hora DESC NULLS LAST, r.isn_internacao DESC
    LIMIT %(limite)s
"""

# Alta efetivada = movimento com destino 1, 3 ou 4 (residência, outro
# hospital, óbito) que ainda é o último do leito: quando o leito é ocupado de
# novo (novo movimento nele), sai da lista. Sem recorte de data: com os
# filtros de clínica e de leito extra/desativado, só sobram leitos reais.
# MAX por leito usa agregação em hash, bem mais rápida que DISTINCT ON nesta
# tabela (~1,2 milhão de linhas).
SQL_ALTAS_EFETIVADAS = f"""
    WITH ultimo_do_leito AS (
        SELECT isn_leito, MAX(isn_internacao_leito) AS isn_internacao_leito
        FROM t_internacao_leito
        WHERE isn_leito IS NOT NULL
        GROUP BY isn_leito
    )
    SELECT
        mov.isn_internacao,
        mov.isn_internacao_leito,
        TRIM(tp.num_prontuario) AS prontuario,
        TRIM(td.dsc_destino) AS destino,
        tc.dsc_clinica AS clinica,
        TRIM(te.dsc_enfermaria) AS enfermaria,
        TRIM(tl.dsc_leito) AS leito,
        {MOMENTO_ALTA} AS data_hora,
        COUNT(*) OVER () AS total
    FROM ultimo_do_leito u
    JOIN t_internacao_leito mov
        ON mov.isn_internacao_leito = u.isn_internacao_leito
    JOIN t_internacao ti ON ti.isn_internacao = mov.isn_internacao
    LEFT JOIN t_paciente tp ON tp.isn_paciente = ti.isn_paciente
    LEFT JOIN t_destino td ON td.isn_destino = mov.isn_destino
    LEFT JOIN t_clinica tc ON tc.isn_clinica = mov.isn_clinica
    LEFT JOIN t_leito tl ON tl.isn_leito = mov.isn_leito
    LEFT JOIN t_enfermaria te ON te.isn_enfermaria = tl.isn_enfermaria
    WHERE ti.isn_tipo_atendimento = 1
      AND mov.isn_destino IN (1, 3, 4)
      AND {LEITO_VALIDO}
      AND {LEITO_NAO_INTERDITADO}
      AND {CLINICA_VALIDA}
      {_filtro_clinica_leito("mov")}
    ORDER BY data_hora DESC NULLS LAST, mov.isn_internacao_leito DESC
    LIMIT %(limite)s
"""


SQL_CLINICAS_FILTRO = """
    SELECT isn_clinica::int AS id, TRIM(dsc_clinica) AS nome
    FROM t_clinica
    WHERE isn_clinica = ANY(%(clinicas)s)
    ORDER BY nome
"""

# A clínica do leito vem da enfermaria (no banco, sempre igual à clínica do
# movimento em t_internacao_leito).
SQL_LEITOS_FILTRO = f"""
    SELECT tl.isn_leito::int AS id, {LEITO_COM_ENFERMARIA} AS nome
    FROM t_leito tl
    JOIN t_enfermaria te ON te.isn_enfermaria = tl.isn_enfermaria
    WHERE te.isn_clinica = %(clinica)s::int
      AND {LEITO_VALIDO}
    ORDER BY TRIM(te.dsc_enfermaria), TRIM(tl.dsc_leito)
"""

FILTRO_CLINICA_LEITO = f"""
      AND {LEITO_VALIDO}
      AND {CLINICA_VALIDA}
      AND (%(clinica)s::int IS NULL OR mov.isn_clinica = %(clinica)s::int)
      AND (%(leito)s::int IS NULL OR mov.isn_leito = %(leito)s::int)
"""

# Altas efetivadas por dia (todas as do período, reocupado o leito ou não).
SQL_ALTAS_POR_DIA = f"""
    WITH dias AS (
        SELECT generate_series(%(inicio)s::date, %(fim)s::date, INTERVAL '1 day')::date AS dia
    ),
    altas AS (
        SELECT COALESCE(mov.dat_alta_info, mov.dat_alta) AS dia, COUNT(*) AS total
        FROM t_internacao_leito mov
        JOIN t_internacao ti ON ti.isn_internacao = mov.isn_internacao
        LEFT JOIN t_leito tl ON tl.isn_leito = mov.isn_leito
        LEFT JOIN t_clinica tc ON tc.isn_clinica = mov.isn_clinica
        WHERE ti.isn_tipo_atendimento = 1
          AND mov.isn_destino IN (1, 3, 4)
          AND COALESCE(mov.dat_alta_info, mov.dat_alta)
              BETWEEN %(inicio)s::date AND %(fim)s::date
          {FILTRO_CLINICA_LEITO}
        GROUP BY 1
    )
    SELECT d.dia, COALESCE(a.total, 0)::int AS total
    FROM dias d
    LEFT JOIN altas a ON a.dia = d.dia
    ORDER BY d.dia
"""

# Relatórios de alta por dia (data do relatório em t_internacao_alta; clínica
# e leito do movimento mais recente da internação, como no painel).
SQL_RELATORIOS_POR_DIA = f"""
    WITH dias AS (
        SELECT generate_series(%(inicio)s::date, %(fim)s::date, INTERVAL '1 day')::date AS dia
    ),
    relatorio AS (
        SELECT tia.isn_internacao, ({MARCADOR_MOMENTO_RELATORIO})::date AS dia
        FROM t_internacao_alta tia
        JOIN t_internacao ti ON ti.isn_internacao = tia.isn_internacao
        WHERE ti.isn_tipo_atendimento = 1
          AND {MARCADOR_CANCELAMENTO}
        GROUP BY tia.isn_internacao
    ),
    ultimo_mov AS (
        SELECT r.isn_internacao, r.dia, MAX(m.isn_internacao_leito) AS isn_internacao_leito
        FROM relatorio r
        JOIN t_internacao_leito m ON m.isn_internacao = r.isn_internacao
        WHERE r.dia BETWEEN %(inicio)s::date AND %(fim)s::date
        GROUP BY r.isn_internacao, r.dia
    ),
    relatorios AS (
        SELECT um.dia, COUNT(*) AS total
        FROM ultimo_mov um
        JOIN t_internacao_leito mov ON mov.isn_internacao_leito = um.isn_internacao_leito
        LEFT JOIN t_leito tl ON tl.isn_leito = mov.isn_leito
        LEFT JOIN t_clinica tc ON tc.isn_clinica = mov.isn_clinica
        WHERE TRUE
          {FILTRO_CLINICA_LEITO}
        GROUP BY um.dia
    )
    SELECT d.dia, COALESCE(r.total, 0)::int AS total
    FROM dias d
    LEFT JOIN relatorios r ON r.dia = d.dia
    ORDER BY d.dia
"""


# Cada alta efetivada do período (mesmos filtros do dashboard), com a data/hora
# do relatório de alta da internação e da nova ocupação do leito (o próximo
# movimento no mesmo leito, de qualquer atendimento).
LIMITE_LINHAS_RELATORIO = 2000

MOMENTO_ENTRADA = (
    f"COALESCE({_momento('p.dat_internacao_info', 'p.hor_internacao_info')}, "
    f"{_momento('p.dat_internacao', 'p.hor_internacao')})"
)

MARCADOR_CTE_RELATORIO = "__CTE_RELATORIO__"

# Relatório de alta das internações da lista (sem t_internacao_alta ou sem
# coluna de data, a CTE fica vazia e as colunas do relatório saem em branco).
CTE_RELATORIO = f"""
        SELECT tia.isn_internacao, {MARCADOR_MOMENTO_RELATORIO} AS data_hora
        FROM t_internacao_alta tia
        WHERE tia.isn_internacao IN (SELECT isn_internacao FROM altas)
          AND {MARCADOR_CANCELAMENTO}
        GROUP BY tia.isn_internacao
"""
CTE_RELATORIO_VAZIA = """
        SELECT NULL::numeric AS isn_internacao, NULL::timestamp AS data_hora
        WHERE FALSE
"""

SQL_TEMPOS_ALTA = f"""
    WITH altas AS (
        SELECT
            mov.isn_internacao,
            mov.isn_internacao_leito,
            mov.isn_leito,
            TRIM(tp.num_prontuario) AS prontuario,
            tc.dsc_clinica AS clinica,
            {LEITO_COM_ENFERMARIA} AS leito,
            {MOMENTO_ALTA} AS alta
        FROM t_internacao_leito mov
        JOIN t_internacao ti ON ti.isn_internacao = mov.isn_internacao
        LEFT JOIN t_paciente tp ON tp.isn_paciente = ti.isn_paciente
        LEFT JOIN t_leito tl ON tl.isn_leito = mov.isn_leito
        LEFT JOIN t_enfermaria te ON te.isn_enfermaria = tl.isn_enfermaria
        LEFT JOIN t_clinica tc ON tc.isn_clinica = mov.isn_clinica
        WHERE ti.isn_tipo_atendimento = 1
          AND mov.isn_destino IN (1, 3, 4)
          AND COALESCE(mov.dat_alta_info, mov.dat_alta)
              BETWEEN %(inicio)s::date AND %(fim)s::date
          {FILTRO_CLINICA_LEITO}
    ),
    relatorio AS ({MARCADOR_CTE_RELATORIO}),
    proxima AS (
        -- a nova ocupação acontece depois da alta, logo dentro ou depois do período
        SELECT a.isn_internacao_leito, MIN(p.isn_internacao_leito) AS isn_proximo
        FROM altas a
        JOIN t_internacao_leito p
            ON p.isn_leito = a.isn_leito
           AND p.isn_internacao_leito > a.isn_internacao_leito
        WHERE COALESCE(p.dat_internacao_info, p.dat_internacao) >= %(inicio)s::date
        GROUP BY a.isn_internacao_leito
    )
    SELECT
        a.isn_internacao::bigint AS isn_internacao,
        a.prontuario,
        a.clinica,
        a.leito,
        r.data_hora AS relatorio,
        a.alta,
        {MOMENTO_ENTRADA} AS nova_ocupacao
    FROM altas a
    LEFT JOIN relatorio r ON r.isn_internacao = a.isn_internacao
    LEFT JOIN proxima px ON px.isn_internacao_leito = a.isn_internacao_leito
    LEFT JOIN t_internacao_leito p ON p.isn_internacao_leito = px.isn_proximo
    ORDER BY a.alta DESC NULLS LAST, a.isn_internacao_leito DESC
"""


# Data/hora do último relatório de alta de algumas internações (para as altas
# efetivadas sem nova ocupação, que vêm da consulta do painel).
SQL_RELATORIO_DAS_INTERNACOES = f"""
    SELECT tia.isn_internacao, {MARCADOR_MOMENTO_RELATORIO} AS data_hora
    FROM t_internacao_alta tia
    WHERE tia.isn_internacao = ANY(%(internacoes)s)
      AND {MARCADOR_CANCELAMENTO}
    GROUP BY tia.isn_internacao
"""
