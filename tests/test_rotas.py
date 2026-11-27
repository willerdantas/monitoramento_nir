"""Rotas, permissões e login (sem banco)."""

import pytest
from werkzeug.security import generate_password_hash

import app as app_nir
import config_nir
from conftest import entrar_como, token_csrf


def test_pagina_inicial_e_o_painel(cliente):
    resposta = cliente.get("/")
    assert resposta.status_code == 200
    assert "Painel de Chamadas" in resposta.get_data(as_text=True)


def test_endereco_antigo_do_painel_redireciona(cliente):
    resposta = cliente.get("/painel-chamadas")
    assert resposta.status_code == 302
    assert resposta.headers["Location"] == "/"


def test_area_restrita_sem_login_vai_para_o_login(cliente):
    for rota in ("/dashboard", "/relatorios", "/configuracao", "/api/dashboard"):
        resposta = cliente.get(rota)
        assert resposta.status_code == 302, rota
        assert resposta.headers["Location"] == "/login", rota


def test_sem_permissao_vai_para_pagina_permitida_sem_laco(cliente):
    # Perfil sem o Dashboard: antes redirecionava /dashboard -> /dashboard.
    entrar_como(cliente, perfil="Recepção", paginas=["relatorios"])
    resposta = cliente.get("/dashboard")
    assert resposta.status_code == 302
    assert resposta.headers["Location"] == "/relatorios"
    assert cliente.get("/relatorios").status_code == 200


def test_sem_nenhuma_pagina_vai_para_o_painel(cliente):
    entrar_como(cliente, perfil="Visitante", paginas=[])
    resposta = cliente.get("/configuracao")
    assert resposta.headers["Location"] == "/"
    assert cliente.get("/login").headers["Location"] == "/"


def test_menu_so_mostra_o_que_o_perfil_pode_abrir(cliente):
    entrar_como(cliente, perfil="Recepção", paginas=["relatorios"])
    pagina = cliente.get("/relatorios").get_data(as_text=True)
    assert 'href="/relatorios"' in pagina
    assert 'href="/dashboard"' not in pagina
    assert 'href="/configuracao"' not in pagina


def test_post_sem_csrf_e_recusado(cliente):
    resposta = cliente.post("/login", data={"login": "admin", "senha": ""})
    assert resposta.status_code == 400


def _entrar(cliente, senha, login="admin"):
    return cliente.post(
        "/login",
        data={"csrf": token_csrf(cliente), "login": login, "senha": senha},
    )


def test_primeiro_acesso_exige_definir_senha(cliente):
    resposta = _entrar(cliente, "")
    assert resposta.headers["Location"] == "/definir-senha"
    # até definir a senha, nenhuma outra página abre
    assert cliente.get("/dashboard").headers["Location"] == "/definir-senha"


@pytest.fixture
def admin_com_senha():
    config_nir.definir_admin_senha_hash(generate_password_hash("senha-certa-123"))


def test_login_do_admin(cliente, admin_com_senha):
    resposta = _entrar(cliente, "senha-certa-123")
    # sem banco do sistema configurado, vai direto para a Configuração
    assert resposta.headers["Location"] == "/configuracao"


def test_login_bloqueia_depois_de_varios_erros(cliente, admin_com_senha):
    for _ in range(app_nir.TENTATIVAS_LOGIN):
        pagina = _entrar(cliente, "errada").get_data(as_text=True)
        assert "Login ou senha inválidos" in pagina

    # Bloqueado: nem a senha certa entra enquanto durar a espera.
    resposta = _entrar(cliente, "senha-certa-123")
    assert resposta.status_code == 200
    assert "Aguarde" in resposta.get_data(as_text=True)


def test_bloqueio_passa_e_acerto_zera_as_falhas(cliente, admin_com_senha, monkeypatch):
    for _ in range(app_nir.TENTATIVAS_LOGIN):
        _entrar(cliente, "errada")
    monkeypatch.setattr(app_nir, "BLOQUEIO_LOGIN", 0)

    assert _entrar(cliente, "senha-certa-123").status_code == 302
    assert app_nir._falhas_login == {}


def test_bloqueio_e_por_login(cliente, admin_com_senha):
    for _ in range(app_nir.TENTATIVAS_LOGIN):
        _entrar(cliente, "errada", login="outro")
    # erros de outro login não bloqueiam o admin
    assert _entrar(cliente, "senha-certa-123").status_code == 302


@pytest.mark.parametrize("consulta", [
    "clinica=%C2%B2",            # "²": isdigit() aceita, int() recusa
    "leito=99999999999",         # maior que um int do PostgreSQL
    "clinica=abc",
    "clinica=1",                 # clínica fora do painel
    "inicio=2026-13-01",
    "inicio=2024-01-01&fim=2026-01-01",   # período longo demais
])
def test_filtros_invalidos_dao_400(cliente, consulta):
    entrar_como(cliente)
    assert cliente.get("/api/dashboard?" + consulta).status_code == 400


def test_saude(cliente):
    assert cliente.get("/saude").get_json() == {"status": "ok"}
