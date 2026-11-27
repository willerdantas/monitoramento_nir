"""
Testes do NIR: rodam sem banco nenhum (as consultas são substituídas por
dados falsos) e com uma pasta de configuração temporária, para nunca ler nem
gravar o config_nir.enc de verdade.
"""

import os
import re
import tempfile

from cryptography.fernet import Fernet

# Antes de importar o app: o load_dotenv() não sobrescreve variáveis já
# definidas, então o .env local não vale nos testes.
os.environ["SECRET_KEY"] = "chave-so-para-testes"
os.environ["NIR_DADOS_DIR"] = tempfile.mkdtemp(prefix="nir-testes-")
os.environ["NIR_CHAVE_CONFIG"] = Fernet.generate_key().decode()

import pytest  # noqa: E402

import app as app_nir  # noqa: E402
import config_nir  # noqa: E402
import painel  # noqa: E402


@pytest.fixture(autouse=True)
def estado_limpo():
    """Cada teste começa sem configuração, sem falhas de login e sem painel."""
    if os.path.exists(config_nir.ARQUIVO_CONFIG):
        os.remove(config_nir.ARQUIVO_CONFIG)
    app_nir._falhas_login.clear()
    painel._falas.clear()
    painel._falas[painel.FRASE_TESTE_VOZ] = None
    painel._chamadas.update(dados=None, versao=0, falhou=False, consultado_em=0.0)
    yield


@pytest.fixture
def cliente():
    app_nir.app.config["TESTING"] = True
    return app_nir.app.test_client()


def entrar_como(cliente, perfil="Administrador", paginas=()):
    with cliente.session_transaction() as sessao:
        sessao["usuario"] = {
            "id": 1, "nome": "Teste", "login": "teste",
            "perfil": perfil, "paginas": list(paginas),
        }


def token_csrf(cliente):
    pagina = cliente.get("/login").get_data(as_text=True)
    return re.search(r'name="csrf" value="([^"]+)"', pagina).group(1)
