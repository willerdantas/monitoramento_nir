FROM python:3.13-slim

# Fuso do hospital: "hoje" e "mês corrente" (filtros do dashboard e dos
# relatórios) dependem dele. Fortaleza é UTC-3 o ano todo (sem horário de
# verão), então vai no formato POSIX: funciona sem o pacote tzdata e sem
# apt-get no build (menos uma dependência de internet no servidor).
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ="<-03>3" \
    NIR_DADOS_DIR=/dados \
    PORT=5005

WORKDIR /app

# Espelho do PyPI, se o servidor não acessa o pypi.org (docker-compose.yml
# passa PIP_INDEX_URL do .env). Proxy: HTTP_PROXY/HTTPS_PROXY, que o Docker
# já repassa para o build.
ARG PIP_INDEX_URL=https://pypi.org/simple
COPY requirements.txt .
RUN pip install --no-cache-dir --default-timeout=60 --retries 5 \
        --index-url "${PIP_INDEX_URL}" -r requirements.txt

COPY . .

# Usuário sem privilégios. Volumes: /dados guarda config_nir.enc, .chave_config
# e .chave_sessao; /segredos, a senha gerada do PostgreSQL do compose.
RUN useradd --create-home --uid 1000 nir \
    && mkdir -p /dados /segredos \
    && chown nir:nir /dados /segredos
USER nir

EXPOSE 5005

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ.get('PORT', '5005') + '/saude', timeout=4)" || exit 1

# Um processo só (o monitor do painel e o cache da voz ficam em memória), com
# threads para atender várias TVs e usuários ao mesmo tempo.
CMD ["sh", "-c", "exec gunicorn --bind 0.0.0.0:${PORT} --workers 1 --threads 16 --timeout 60 --access-logfile - wsgi:app"]
