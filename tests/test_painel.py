"""Painel de chamadas: listas, frases da voz e monitor (sem banco)."""

from contextlib import contextmanager

import consultas
import painel
import voz


def _linha(**campos):
    base = {
        "isn_internacao": 1, "prontuario": "123456", "clinica": "UNIDADE G ",
        "enfermaria": "403", "leito": "18", "data_hora": "2026-11-25T10:00:00",
    }
    return {**base, **campos}


def test_frase_fala_clinica_leito_e_status_sem_enfermaria():
    assert (painel.frase_chamada(_linha(), "Alta efetivada")
            == "UNIDADE G. Leito 18. Alta efetivada.")


def test_frase_sem_clinica_nem_leito():
    assert (painel.frase_chamada(_linha(clinica=None, leito=None), "Relatório de alta")
            == "Clínica não informada. Leito não informado. Relatório de alta.")


def _dados_falsos(monkeypatch, relatorios, efetivadas):
    @contextmanager
    def conectar(*args, **kwargs):
        yield object()

    def consultar_lista(conn, sql, parametros):
        # cópias: o painel altera as linhas (tira o prontuário, põe a fala)
        linhas = relatorios if sql.startswith(painel.SQL_RELATORIOS_ALTA[:40]) else efetivadas
        return [dict(l) for l in linhas], len(linhas), False

    monkeypatch.setattr(painel.config_nir, "conectar", conectar)
    monkeypatch.setattr(painel, "preparar_relatorio",
                        lambda conn: consultas.RelatorioAlta({}))
    monkeypatch.setattr(painel, "consultar_lista", consultar_lista)


def test_painel_publico_sem_prontuario_e_com_a_fala(monkeypatch):
    _dados_falsos(monkeypatch, [_linha()], [_linha(isn_internacao_leito=9, destino="RESIDÊNCIA")])
    dados = painel.consultar_chamadas()

    for linha in dados["relatorio_alta"] + dados["altas_efetivadas"]:
        assert "prontuario" not in linha
    assert dados["relatorio_alta"][0]["fala"] == "UNIDADE G. Leito 18. Relatório de alta."
    assert dados["altas_efetivadas"][0]["fala"] == "UNIDADE G. Leito 18. Alta efetivada."


def test_erro_inesperado_nao_derruba_o_monitor(monkeypatch):
    painel._chamadas["dados"] = {"relatorio_alta": [], "altas_efetivadas": []}

    def falha():
        raise RuntimeError("erro fora do previsto")

    monkeypatch.setattr(painel, "consultar_chamadas", falha)
    painel._atualizar_chamadas()          # não levanta exceção

    assert painel._chamadas["falhou"] is True
    assert painel._chamadas["dados"] == {"relatorio_alta": [], "altas_efetivadas": []}


def test_consulta_recente_nao_se_repete(monkeypatch):
    chamadas = []
    monkeypatch.setattr(painel, "consultar_chamadas", lambda: chamadas.append(1))
    painel._chamadas["consultado_em"] = painel.time.monotonic()

    painel._atualizar_chamadas(se_mais_antigo_que=10)
    assert chamadas == []
    painel._atualizar_chamadas()
    assert chamadas == [1]


def test_falas_guardadas_tem_limite_e_mantem_o_teste(monkeypatch):
    monkeypatch.setattr(painel, "FALAS_GUARDADAS", 3)
    with painel._chamadas_lock:
        for i in range(10):
            painel.guardar_falas({
                "relatorio_alta": [{"fala": f"frase {i}"}], "altas_efetivadas": [],
            })

    assert len(painel._falas) == 3
    assert painel.FRASE_TESTE_VOZ in painel._falas
    assert "frase 9" in painel._falas and "frase 0" not in painel._falas


def test_voz_recusa_texto_livre(cliente, monkeypatch):
    monkeypatch.setattr(voz, "sintetizar", lambda texto: b"MP3")
    assert cliente.get("/api/voz?texto=qualquer coisa").status_code == 403


def test_voz_aceita_teste_e_chamadas_do_painel(cliente, monkeypatch):
    monkeypatch.setattr(voz, "sintetizar", lambda texto: b"MP3")
    with painel._chamadas_lock:
        painel.guardar_falas({
            "relatorio_alta": [{"fala": "UNIDADE G. Leito 18. Relatório de alta."}],
            "altas_efetivadas": [],
        })

    for texto in (painel.FRASE_TESTE_VOZ, "UNIDADE G. Leito 18. Relatório de alta."):
        resposta = cliente.get("/api/voz", query_string={"texto": texto})
        assert resposta.status_code == 200
        assert resposta.mimetype == "audio/mpeg"


def test_api_chamadas_responde_204_sem_mudanca(cliente, monkeypatch):
    _dados_falsos(monkeypatch, [_linha()], [])
    primeira = cliente.get("/api/chamadas").get_json()
    assert primeira["total_relatorio_alta"] == 1
    # a frase das chamadas novas passa a ser aceita pela voz
    assert painel.fala_permitida(primeira["relatorio_alta"][0]["fala"])

    resposta = cliente.get("/api/chamadas", query_string={"versao": primeira["versao"]})
    assert resposta.status_code == 204
