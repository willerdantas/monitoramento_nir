"""
wsgi.py

Entrada do servidor de produção (gunicorn wsgi:app, ver Dockerfile). Faz a
mesma preparação do "python app.py": cria o schema painel_nir no banco do
sistema, se ele já estiver configurado.

Use um único processo do gunicorn (com várias threads): o monitor do painel
de chamadas e o cache da voz ficam em memória, e cada processo teria os seus.
"""

from app import app, iniciar

iniciar()

__all__ = ["app"]
