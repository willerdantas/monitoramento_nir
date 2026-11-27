"""
voz.py

Voz do painel de chamadas: gera o áudio (MP3) no servidor com as vozes
neurais da Microsoft (biblioteca edge-tts), bem mais naturais que a voz do
navegador. Precisa de internet no servidor; se falhar, o painel usa a voz do
navegador (static/js/painel.js).

O texto enviado é só a chamada ("Unidade G. Leito 18. Alta efetivada."),
sem dados do paciente. Cada frase é gerada uma vez e fica em cache.
"""

import asyncio
import os
from functools import lru_cache

import edge_tts

# Vozes pt-BR: pt-BR-FranciscaNeural, pt-BR-AntonioNeural,
# pt-BR-ThalitaMultilingualNeural.
VOZ = os.getenv("NIR_VOZ", "pt-BR-FranciscaNeural")
VELOCIDADE = os.getenv("NIR_VOZ_VELOCIDADE", "-5%")
# Servidor atrás de proxy: o edge-tts não lê HTTPS_PROXY sozinho.
PROXY = os.getenv("HTTPS_PROXY") or os.getenv("HTTP_PROXY") or None
TAMANHO_MAXIMO = 200
TEMPO_LIMITE = 15  # segundos


@lru_cache(maxsize=256)
def sintetizar(texto):
    """MP3 da frase. Falhas levantam exceção (e não entram no cache)."""
    return asyncio.run(asyncio.wait_for(_gerar(texto), TEMPO_LIMITE))


async def _gerar(texto):
    audio = bytearray()
    comunicacao = edge_tts.Communicate(texto, VOZ, rate=VELOCIDADE, proxy=PROXY)
    async for parte in comunicacao.stream():
        if parte["type"] == "audio":
            audio.extend(parte["data"])
    if not audio:
        raise RuntimeError("O serviço de voz não devolveu áudio.")
    return bytes(audio)
