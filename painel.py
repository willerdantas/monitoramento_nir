"""
painel.py

Dados do painel de chamadas (rota pública "/"): as duas listas (relatórios de
alta e altas efetivadas), a frase que a voz fala de cada uma e o monitor que
consulta a base hospitalar em segundo plano.
"""

import logging
import os
import secrets
import threading
import time

import psycopg

import config_nir
from consultas import (
    LIMITE_PAINEL, MARCADOR_MOMENTO_RELATORIO, SQL_ALTAS_EFETIVADAS,
    SQL_RELATORIOS_ALTA, momento_relatorio,
)

log = logging.getLogger(__name__)


# Parâmetros das duas listas no painel: sem filtro de clínica e de leito.
PARAMETROS_PAINEL = {"limite": LIMITE_PAINEL, "clinica": None, "leito": None}


def consultar_lista(conn, sql, parametros):
    """Executa uma lista do painel e devolve (linhas, total, erro)."""
    try:
        registros = conn.execute(sql, parametros).fetchall()
    except psycopg.Error:
        # Uma lista com problema não derruba a outra.
        log.exception("Falha numa consulta do painel de chamadas")
        conn.rollback()
        return [], 0, True

    total = registros[0]["total"] if registros else 0
    linhas = []
    for registro in registros:
        linha = {k: v for k, v in registro.items() if k != "total"}
        if linha["data_hora"] is not None:
            linha["data_hora"] = linha["data_hora"].isoformat()
        linhas.append(linha)
    return linhas, total, False


# Frase de teste ao ativar a voz (igual à de static/js/painel.js).
FRASE_TESTE_VOZ = "Chamada por voz ativada."


def frase_chamada(linha, status):
    """O que a voz fala: clínica, só o leito (sem enfermaria) e o status.

    Horário e destino ficam só na tela."""
    clinica = (linha.get("clinica") or "").strip() or "Clínica não informada"
    leito = f"Leito {linha['leito']}" if linha.get("leito") else "Leito não informado"
    return f"{clinica}. {leito}. {status}."


def consultar_chamadas():
    """As duas listas do painel; None se a base hospitalar não responder."""
    try:
        with config_nir.conectar("hospital", connect_timeout=5) as conn:
            sql_relatorios = SQL_RELATORIOS_ALTA.replace(
                MARCADOR_MOMENTO_RELATORIO, momento_relatorio(conn)
            )
            relatorios, total_relatorios, erro_relatorios = consultar_lista(
                conn, sql_relatorios, PARAMETROS_PAINEL
            )
            efetivadas, total_efetivadas, erro_efetivadas = consultar_lista(
                conn, SQL_ALTAS_EFETIVADAS, PARAMETROS_PAINEL
            )
    except config_nir.ConfiguracaoAusente as erro:
        # Situação esperada antes da configuração: aviso curto, sem traceback
        # (o monitor tentaria de novo a cada INTERVALO_CHAMADAS segundos).
        log.warning("Painel de chamadas sem base hospitalar: %s", erro)
        return None
    except psycopg.Error:
        log.exception("Falha na consulta das chamadas")
        return None

    if erro_relatorios and erro_efetivadas:
        return None

    # O painel é público: sem prontuário.
    for linha in relatorios + efetivadas:
        linha.pop("prontuario", None)
    for linha in relatorios:
        linha["fala"] = frase_chamada(linha, "Relatório de alta")
    for linha in efetivadas:
        linha["fala"] = frase_chamada(linha, "Alta efetivada")

    return {
        "relatorio_alta": relatorios,
        "altas_efetivadas": efetivadas,
        "total_relatorio_alta": total_relatorios,
        "total_altas_efetivadas": total_efetivadas,
        "erro_relatorio_alta": erro_relatorios,
        "erro_altas_efetivadas": erro_efetivadas,
    }


# Painel em tempo real: uma thread consulta a base hospitalar a cada
# INTERVALO_CHAMADAS segundos e guarda o resultado com uma versão, que muda
# quando entra, sai ou muda alguma movimentação. Os painéis abertos só
# perguntam se a versão mudou, então a carga no banco é a mesma com uma ou
# várias TVs; sem painel aberto por PAINEL_OCIOSO_APOS segundos, para de consultar.
INTERVALO_CHAMADAS = int(os.getenv("NIR_INTERVALO_CHAMADAS", "5"))
PAINEL_OCIOSO_APOS = 120

_chamadas = {
    "dados": None,
    "versao": 0,
    "falhou": False,
    "consultado_em": 0.0,
    "acessado_em": 0.0,
    "thread": None,
}
_chamadas_lock = threading.Lock()
# muda a cada vez que o servidor sobe: uma versão antiga nunca é confundida
_chamadas_id = secrets.token_hex(4)
# Uma consulta à base por vez: TVs abrindo juntas esperam a mesma consulta.
_atualizacao_lock = threading.Lock()
# Frases que a /api/voz aceita: as das chamadas recentes (inclusive as que
# acabaram de sair da lista e ainda estão na fila de voz das TVs).
FALAS_GUARDADAS = 500
_falas = {FRASE_TESTE_VOZ: None}


def _atualizar_chamadas(se_mais_antigo_que=None):
    with _atualizacao_lock:
        # Quem esperou outra atualização terminar aproveita o resultado dela.
        if (
            se_mais_antigo_que is not None
            and time.monotonic() - _chamadas["consultado_em"] <= se_mais_antigo_que
        ):
            return

        try:
            dados = consultar_chamadas()
        except Exception:
            # Erro fora do previsto: vira falha de atualização, e o monitor segue.
            log.exception("Falha inesperada ao atualizar o painel")
            dados = None

        with _chamadas_lock:
            _chamadas["consultado_em"] = time.monotonic()
            _chamadas["falhou"] = dados is None
            # numa falha fica o último resultado bom, com o aviso de falha
            if dados is not None and dados != _chamadas["dados"]:
                _chamadas["dados"] = dados
                _chamadas["versao"] += 1
                guardar_falas(dados)


def guardar_falas(dados):
    """Guarda as frases das chamadas (chamar com _chamadas_lock)."""
    for linha in dados["relatorio_alta"] + dados["altas_efetivadas"]:
        _falas.pop(linha["fala"], None)
        _falas[linha["fala"]] = None       # dict mantém a ordem: mais recente no fim
    while len(_falas) > FALAS_GUARDADAS:
        antiga = next(iter(_falas))
        if antiga == FRASE_TESTE_VOZ:
            _falas[antiga] = _falas.pop(antiga)
            continue
        del _falas[antiga]


def fala_permitida(texto):
    with _chamadas_lock:
        return texto in _falas


def _monitorar_chamadas():
    while True:
        time.sleep(INTERVALO_CHAMADAS)
        if time.monotonic() - _chamadas["acessado_em"] > PAINEL_OCIOSO_APOS:
            continue
        _atualizar_chamadas()


def chamadas_atuais():
    """(dados, versão, falhou) do painel, iniciando o monitor se preciso."""
    with _chamadas_lock:
        agora = time.monotonic()
        _chamadas["acessado_em"] = agora
        if _chamadas["thread"] is None:
            _chamadas["thread"] = threading.Thread(
                target=_monitorar_chamadas, name="monitor-chamadas", daemon=True
            )
            _chamadas["thread"].start()
        # primeira consulta, ou o monitor estava parado por falta de painel aberto
        desatualizado = agora - _chamadas["consultado_em"] > 2 * INTERVALO_CHAMADAS

    if desatualizado:
        _atualizar_chamadas(se_mais_antigo_que=2 * INTERVALO_CHAMADAS)

    with _chamadas_lock:
        return (
            _chamadas["dados"],
            f"{_chamadas_id}-{_chamadas['versao']}",
            _chamadas["falhou"],
        )
