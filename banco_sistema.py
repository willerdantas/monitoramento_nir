"""
banco_sistema.py

Banco do sistema do NIR (conexão "sistema" em config_nir): cria o schema
painel_nir e as tabelas administrativas (usuários, perfis, páginas, auditoria).
"""

import config_nir

# Páginas da área restrita (chave = endpoint em app.py), na ordem do menu.
PAGINAS = [
    ("dashboard", "Dashboard"),
    ("relatorios", "Relatórios"),
    ("usuarios", "Usuários"),
    ("perfis", "Perfis de acesso"),
    ("configuracao", "Configuração do banco"),
]


def inicializar_banco(cfg=None):
    """Cria o schema painel_nir e as tabelas administrativas, se faltarem."""
    with config_nir.conectar("sistema", cfg, connect_timeout=5) as conn:
        conn.execute("CREATE SCHEMA IF NOT EXISTS painel_nir")

        comandos = [
            """
            CREATE TABLE IF NOT EXISTS painel_nir.perfis (
                id BIGSERIAL PRIMARY KEY,
                nome VARCHAR(100) UNIQUE NOT NULL,
                descricao TEXT
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS painel_nir.paginas (
                id BIGSERIAL PRIMARY KEY,
                chave VARCHAR(60) UNIQUE NOT NULL,
                nome VARCHAR(100) NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS painel_nir.usuarios (
                id BIGSERIAL PRIMARY KEY,
                nome VARCHAR(150) NOT NULL,
                login VARCHAR(80) UNIQUE NOT NULL,
                senha_hash TEXT NOT NULL,
                perfil_id BIGINT REFERENCES painel_nir.perfis(id),
                ativo BOOLEAN NOT NULL DEFAULT TRUE,
                criado_em TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS painel_nir.perfil_paginas (
                perfil_id BIGINT REFERENCES painel_nir.perfis(id)
                    ON DELETE CASCADE,
                pagina_id BIGINT REFERENCES painel_nir.paginas(id)
                    ON DELETE CASCADE,
                PRIMARY KEY (perfil_id, pagina_id)
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS painel_nir.configuracoes (
                chave VARCHAR(100) PRIMARY KEY,
                valor TEXT NOT NULL,
                atualizado_em TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS painel_nir.auditoria (
                id BIGSERIAL PRIMARY KEY,
                usuario_id BIGINT,
                acao TEXT NOT NULL,
                detalhes JSONB NOT NULL DEFAULT '{}'::jsonb,
                criado_em TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """
        ]

        for comando in comandos:
            conn.execute(comando)

        for chave, nome in PAGINAS:
            conn.execute(
                """
                INSERT INTO painel_nir.paginas (chave, nome)
                VALUES (%s, %s)
                ON CONFLICT (chave) DO NOTHING
                """,
                (chave, nome),
            )

        conn.execute(
            """
            INSERT INTO painel_nir.perfis (nome, descricao)
            VALUES ('Administrador', 'Acesso administrativo')
            ON CONFLICT (nome) DO NOTHING
            """
        )

        admin = conn.execute(
            """
            SELECT id FROM painel_nir.perfis
            WHERE nome = 'Administrador'
            """
        ).fetchone()

        conn.execute(
            """
            INSERT INTO painel_nir.perfil_paginas (perfil_id, pagina_id)
            SELECT %s, id FROM painel_nir.paginas
            ON CONFLICT DO NOTHING
            """,
            (admin["id"],),
        )
