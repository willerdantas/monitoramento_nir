FROM python:3.13-slim

# Fuso do hospital: "hoje" e "mês corrente" (filtros, janela das altas) dependem dele.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=America/Fortaleza \
    NIR_DADOS_DIR=/dados \
    PORT=5005

RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Usuário sem privilégios; /dados guarda config_nir.enc e .chave_config (volume).
RUN useradd --create-home --uid 1000 nir \
    && mkdir -p /dados \
    && chown nir:nir /dados
USER nir

EXPOSE 5005

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ.get('PORT', '5005') + '/saude', timeout=4)" || exit 1

# Um processo só (o monitor do painel e o cache da voz ficam em memória), com
# threads para atender várias TVs e usuários ao mesmo tempo.
CMD ["sh", "-c", "exec gunicorn --bind 0.0.0.0:${PORT} --workers 1 --threads 16 --timeout 60 --access-logfile - wsgi:app"]
