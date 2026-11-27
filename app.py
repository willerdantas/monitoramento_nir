
import os
import secrets
import threading
import time
from datetime import date
from functools import wraps

import psycopg
from dotenv import load_dotenv
from flask import (
    Flask, render_template, request, redirect,
    url_for, session, flash, jsonify, abort, Response
)
from werkzeug.security import generate_password_hash, check_password_hash

# Antes dos módulos do NIR: eles leem variáveis do .env ao serem importados.
load_dotenv()

import config_nir  # noqa: E402
import painel  # noqa: E402
import voz  # noqa: E402
from banco_sistema import PAGINAS, inicializar_banco  # noqa: E402
from consultas import (  # noqa: E402
    CLINICAS_PAINEL, CTE_RELATORIO, CTE_RELATORIO_VAZIA, LIMITE_LINHAS_RELATORIO,
    MARCADOR_CTE_RELATORIO, MARCADOR_MOMENTO_RELATORIO,
    SQL_ALTAS_EFETIVADAS, SQL_ALTAS_POR_DIA, SQL_CLINICAS_FILTRO,
    SQL_LEITOS_FILTRO, SQL_RELATORIO_DAS_INTERNACOES, SQL_RELATORIOS_ALTA,
    SQL_RELATORIOS_POR_DIA, SQL_TEMPOS_ALTA, momento_relatorio,
)

app = Flask(__name__)
# SECRET_KEY do ambiente ou, sem ela (Docker sem .env), uma gerada no volume.
app.secret_key = config_nir.chave_sessao()

# Usuário administrador local: a senha fica no config_nir.enc (não no banco),
# para sempre ser possível entrar e corrigir as conexões.
ADMIN_LOGIN = "admin"
TAMANHO_MINIMO_SENHA = 8

# Falhas de banco que as rotas tratam como "dados indisponíveis".
ERROS_BANCO = (psycopg.Error, config_nir.ConfiguracaoAusente)


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


app.jinja_env.globals["csrf_token"] = csrf_token


@app.before_request
def verificar_requisicao():
    if request.method == "POST":
        enviado = (
            request.headers.get("X-CSRF-Token")
            or request.form.get("csrf")
            or ""
        )
        esperado = session.get("csrf", "")
        # sessão sem token (nenhum formulário aberto) nunca vale: "" == ""
        if not esperado or not secrets.compare_digest(enviado, esperado):
            abort(400, "Formulário expirado. Recarregue a página.")

    # Primeiro acesso do admin: nada além de definir a senha.
    usuario = session.get("usuario")
    if (
        usuario
        and usuario.get("definir_senha")
        and request.endpoint not in ("definir_senha", "sair", "static")
    ):
        return redirect(url_for("definir_senha"))


def tem_acesso(pagina):
    usuario = session.get("usuario")
    if not usuario:
        return False

    return (
        usuario["perfil"] == "Administrador"
        or pagina in usuario["paginas"]
    )


def pagina_inicial():
    """Primeira página da área restrita que o usuário pode abrir (ou o painel)."""
    for chave, _ in PAGINAS:
        if tem_acesso(chave):
            return url_for(chave)
    return url_for("painel_chamadas")


def requer_acesso(*paginas):
    """Exige login e acesso a pelo menos uma das páginas."""
    def decorador(funcao):
        @wraps(funcao)
        def executar(*args, **kwargs):
            if not session.get("usuario"):
                return redirect(url_for("login"))

            if not any(tem_acesso(pagina) for pagina in paginas):
                flash("Você não tem permissão para acessar esta página.")
                # só páginas permitidas: nunca volta para a página negada
                return redirect(pagina_inicial())

            return funcao(*args, **kwargs)

        return executar
    return decorador


def entrar_admin(definir_senha=False):
    session.clear()
    session["usuario"] = {
        "id": None,
        "nome": "Administrador",
        "login": ADMIN_LOGIN,
        "perfil": "Administrador",
        "paginas": [chave for chave, _ in PAGINAS],
        "definir_senha": definir_senha,
    }


def primeiro_acesso():
    """Admin ainda sem senha (entra com login admin e senha em branco)."""
    try:
        return config_nir.admin_senha_hash() is None
    except config_nir.ConfiguracaoIlegivel:
        return False


# Limite de tentativas: depois de TENTATIVAS_LOGIN erros seguidos do mesmo
# login no mesmo endereço, cada nova tentativa espera BLOQUEIO_LOGIN segundos
# desde o último erro. Fica em memória (um processo só, ver README).
TENTATIVAS_LOGIN = 5
BLOQUEIO_LOGIN = 60
_falhas_login = {}
_falhas_login_lock = threading.Lock()


def _chave_login(login_informado):
    return (request.remote_addr or "", login_informado.lower())


def espera_login(login_informado):
    """Segundos até poder tentar de novo (0 = pode tentar agora)."""
    with _falhas_login_lock:
        falhas, ultimo_erro = _falhas_login.get(
            _chave_login(login_informado), (0, 0.0)
        )
    if falhas < TENTATIVAS_LOGIN:
        return 0
    restante = BLOQUEIO_LOGIN - (time.monotonic() - ultimo_erro)
    return int(restante) + 1 if restante > 0 else 0


def registrar_falha_login(login_informado):
    agora = time.monotonic()
    with _falhas_login_lock:
        if len(_falhas_login) > 1000:
            # descarta quem já passou do bloqueio (logins inventados em série)
            for chave, (_, ultimo_erro) in list(_falhas_login.items()):
                if agora - ultimo_erro > BLOQUEIO_LOGIN:
                    del _falhas_login[chave]
        chave = _chave_login(login_informado)
        falhas, _ = _falhas_login.get(chave, (0, 0.0))
        _falhas_login[chave] = (falhas + 1, agora)


def limpar_falhas_login(login_informado):
    with _falhas_login_lock:
        _falhas_login.pop(_chave_login(login_informado), None)


def login_admin(senha):
    """Trata o login do admin local; devolve a resposta ou None se falhou."""
    senha_hash = config_nir.admin_senha_hash()

    if senha_hash is None:
        if senha:
            return None
        entrar_admin(definir_senha=True)
        return redirect(url_for("definir_senha"))

    if not check_password_hash(senha_hash, senha):
        return None

    entrar_admin()
    if not config_nir.configurado("sistema"):
        return redirect(url_for("configuracao"))
    return redirect(pagina_inicial())


def login_usuario(login_informado, senha):
    """Login de um usuário do banco do sistema; resposta ou None se falhou."""
    with config_nir.conectar("sistema") as conn:
        usuario = conn.execute(
            """
            SELECT u.*, p.nome AS perfil
            FROM painel_nir.usuarios u
            LEFT JOIN painel_nir.perfis p
                ON p.id = u.perfil_id
            WHERE u.login = %s AND u.ativo = TRUE
            """,
            (login_informado,),
        ).fetchone()

        if not usuario or not check_password_hash(usuario["senha_hash"], senha):
            return None

        paginas = conn.execute(
            """
            SELECT pg.chave
            FROM painel_nir.perfil_paginas pp
            JOIN painel_nir.paginas pg
                ON pg.id = pp.pagina_id
            WHERE pp.perfil_id = %s
            """,
            (usuario["perfil_id"],),
        ).fetchall()

    session.clear()
    session["usuario"] = {
        "id": usuario["id"],
        "nome": usuario["nome"],
        "login": usuario["login"],
        "perfil": usuario["perfil"],
        "paginas": [p["chave"] for p in paginas],
    }
    return redirect(pagina_inicial())


def tentar_login(login_informado, senha):
    """Resposta do login bem-sucedido; senão registra a mensagem e devolve None."""
    espera = espera_login(login_informado)
    if espera:
        flash(f"Muitas tentativas sem sucesso. Aguarde {espera} segundos.")
        return None

    try:
        if login_informado == ADMIN_LOGIN:
            resposta = login_admin(senha)
        else:
            resposta = login_usuario(login_informado, senha)

    except config_nir.ConfiguracaoIlegivel as erro:
        flash(str(erro))
        return None

    except config_nir.ConfiguracaoAusente:
        flash(
            "O banco do sistema ainda não foi configurado. "
            "Entre com o usuário admin para configurá-lo."
        )
        return None

    except psycopg.Error:
        app.logger.exception("Falha ao consultar o banco")
        flash("Não foi possível acessar o banco de dados.")
        return None

    if resposta is None:
        registrar_falha_login(login_informado)
        flash("Login ou senha inválidos.")
    else:
        limpar_falhas_login(login_informado)
    return resposta


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET" and session.get("usuario"):
        return redirect(pagina_inicial())

    if request.method == "POST":
        resposta = tentar_login(
            request.form.get("login", "").strip(),
            request.form.get("senha", ""),
        )
        if resposta:
            return resposta

    return render_template("login.html", primeiro_acesso=primeiro_acesso())


@app.route("/definir-senha", methods=["GET", "POST"])
def definir_senha():
    usuario = session.get("usuario")
    if not usuario or not usuario.get("definir_senha"):
        return redirect(url_for("login"))

    if request.method == "POST":
        senha = request.form.get("senha", "")
        confirmacao = request.form.get("confirmacao", "")

        if len(senha) < TAMANHO_MINIMO_SENHA:
            flash(f"A senha deve ter pelo menos {TAMANHO_MINIMO_SENHA} caracteres.")
        elif senha != confirmacao:
            flash("A confirmação não confere com a senha.")
        else:
            config_nir.definir_admin_senha_hash(generate_password_hash(senha))
            usuario["definir_senha"] = False
            session["usuario"] = usuario
            flash("Senha definida. Agora configure as conexões com o banco.", "ok")
            return redirect(url_for("configuracao"))

    return render_template(
        "definir_senha.html", tamanho_minimo=TAMANHO_MINIMO_SENHA
    )


@app.route("/sair")
def sair():
    session.clear()
    return redirect(url_for("login"))


@app.route("/")
def painel_chamadas():
    # Painel público: não exiba dados identificáveis sem autorização.
    return render_template("painel.html")


@app.route("/painel-chamadas")
def painel_chamadas_antigo():
    # Endereço anterior do painel, ainda salvo nas TVs.
    return redirect(url_for("painel_chamadas"))


@app.route("/dashboard")
@requer_acesso("dashboard")
def dashboard():
    inicio, fim = periodo_padrao()
    return render_template(
        "dashboard.html", inicio=inicio.isoformat(), fim=fim.isoformat()
    )


@app.route("/relatorios")
@requer_acesso("relatorios")
def relatorios():
    inicio, fim = periodo_padrao()
    return render_template(
        "relatorios.html", inicio=inicio.isoformat(), fim=fim.isoformat()
    )


@app.route("/usuarios")
@requer_acesso("usuarios")
def usuarios():
    return render_template("usuarios.html")


@app.route("/perfis")
@requer_acesso("perfis")
def perfis():
    return render_template("perfis.html")


@app.route("/configuracao")
@requer_acesso("configuracao")
def configuracao():
    bancos, tem_senha, senha_automatica, erro_config = {}, {}, {}, None

    try:
        for tipo in config_nir.TIPOS:
            cfg = config_nir.banco(tipo)
            tem_senha[tipo] = bool(cfg.pop("password"))
            senha_automatica[tipo] = config_nir.senha_automatica(tipo)
            bancos[tipo] = cfg
    except config_nir.ConfiguracaoIlegivel as erro:
        erro_config = str(erro)
        for tipo in config_nir.TIPOS:
            bancos[tipo] = {
                campo: config_nir.PADROES[campo]
                for campo in config_nir.CAMPOS[tipo] if campo != "password"
            }
            tem_senha[tipo] = False
            senha_automatica[tipo] = False

    return render_template(
        "configuracao.html",
        bancos=bancos,
        tem_senha=tem_senha,
        senha_automatica=senha_automatica,
        erro_config=erro_config,
        schema_sistema=config_nir.SCHEMA_SISTEMA,
    )


def dados_conexao():
    """Tipo e configuração enviados pela tela de configuração (JSON)."""
    dados = request.get_json(silent=True) or {}
    tipo = dados.get("tipo")
    if tipo not in config_nir.TIPOS:
        abort(400, "Tipo de conexão inválido.")
    return tipo, config_nir.mesclar(tipo, dados)


@app.route("/configuracao/testar", methods=["POST"])
@requer_acesso("configuracao")
def configuracao_testar():
    tipo, cfg = dados_conexao()

    erros = config_nir.validar(tipo, cfg)
    if erros:
        return jsonify({"ok": False, "erro": " ".join(erros)})

    return jsonify(config_nir.testar(tipo, cfg))


@app.route("/configuracao/salvar", methods=["POST"])
@requer_acesso("configuracao")
def configuracao_salvar():
    tipo, cfg = dados_conexao()

    erros = config_nir.validar(tipo, cfg)
    if erros:
        return jsonify({"ok": False, "erro": " ".join(erros)})

    # Só salva uma conexão que funciona.
    teste = config_nir.testar(tipo, cfg)
    if not teste["ok"]:
        return jsonify(teste)

    if tipo == "sistema":
        # Cria o que faltar: o banco, o schema painel_nir e as tabelas.
        try:
            if not teste["banco_existe"]:
                config_nir.criar_banco(cfg)
                teste["banco_criado"] = True
            inicializar_banco(cfg)
        except psycopg.Error as erro:
            app.logger.exception("Falha ao criar o banco do sistema")
            return jsonify({
                "ok": False,
                "erro": "Conectou, mas não foi possível criar o banco "
                        f"{cfg['dbname']}, o schema {config_nir.SCHEMA_SISTEMA} "
                        "e as tabelas: " + config_nir.mensagem_erro(erro),
                "sql_schema": teste.get("sql_schema"),
            })
        teste["schema_criado"] = not teste["schema_existe"]

    config_nir.salvar_banco(tipo, cfg)
    return jsonify(teste)


@app.route("/api/chamadas")
def api_chamadas():
    dados, versao, falhou = painel.chamadas_atuais()
    if dados is None:
        return jsonify({"erro": "Falha ao consultar dados hospitalares"}), 503

    # Nada mudou desde a versão que o painel já tem: resposta vazia.
    if not falhou and request.args.get("versao") == versao:
        return "", 204

    resposta = jsonify({**dados, "versao": versao, "falha_atualizacao": falhou})
    resposta.headers["Cache-Control"] = "no-store"
    return resposta


# ---------------------------------------------------------------- dashboard
# Filtros: clínica (só as do painel), leito e período (padrão: do dia 1º do
# mês corrente até hoje). Mesmas regras do painel: só internações
# (isn_tipo_atendimento = 1), sem leitos extras ou desativados.
PERIODO_MAXIMO_DIAS = 366

def _data_param(nome, padrao):
    valor = request.args.get(nome, "").strip()
    if not valor:
        return padrao
    try:
        return date.fromisoformat(valor)
    except ValueError:
        abort(400, f"Data inválida em {nome}.")


def _inteiro_param(nome):
    valor = request.args.get(nome, "").strip()
    if not valor:
        return None
    # isascii: isdigit sozinho aceita "²", que o int() recusa
    if not (valor.isascii() and valor.isdigit()) or len(valor) > 9:
        abort(400, f"Valor inválido em {nome}.")
    return int(valor)


def periodo_padrao():
    hoje = date.today()
    return hoje.replace(day=1), hoje


def filtros_periodo():
    """Filtros da requisição, validados, como parâmetros das consultas."""
    padrao_inicio, padrao_fim = periodo_padrao()
    inicio = _data_param("inicio", padrao_inicio)
    fim = _data_param("fim", padrao_fim)
    if fim < inicio:
        inicio, fim = fim, inicio
    if (fim - inicio).days >= PERIODO_MAXIMO_DIAS:
        abort(400, f"O período pode ter no máximo {PERIODO_MAXIMO_DIAS} dias.")

    clinica = _inteiro_param("clinica")
    if clinica is not None and clinica not in CLINICAS_PAINEL:
        abort(400, "Clínica fora do painel.")

    return {
        "inicio": inicio,
        "fim": fim,
        "clinica": clinica,
        "leito": _inteiro_param("leito"),
    }


def serie_por_dia(conn, sql, parametros):
    """(dias, valores, erro) de uma consulta por dia."""
    try:
        linhas = conn.execute(sql, parametros).fetchall()
    except psycopg.Error:
        app.logger.exception("Falha numa série do dashboard")
        conn.rollback()
        return [], [], True
    return (
        [linha["dia"].isoformat() for linha in linhas],
        [linha["total"] for linha in linhas],
        False,
    )


@app.route("/api/filtros")
@requer_acesso("dashboard", "relatorios")
def api_filtros():
    clinica = _inteiro_param("clinica")
    try:
        with config_nir.conectar("hospital") as conn:
            clinicas = conn.execute(
                SQL_CLINICAS_FILTRO, {"clinicas": list(CLINICAS_PAINEL)}
            ).fetchall()
            leitos = []
            if clinica is not None and clinica in CLINICAS_PAINEL:
                leitos = conn.execute(
                    SQL_LEITOS_FILTRO, {"clinica": clinica}
                ).fetchall()
    except ERROS_BANCO:
        app.logger.exception("Falha ao carregar os filtros")
        return jsonify({"erro": "Falha ao carregar os filtros"}), 503

    return jsonify({"clinicas": clinicas, "leitos": leitos})


@app.route("/api/dashboard")
@requer_acesso("dashboard")
def api_dashboard():
    parametros = filtros_periodo()

    try:
        with config_nir.conectar("hospital") as conn:
            momento = momento_relatorio(conn)
            if momento == "NULL::timestamp":
                # sem coluna de data em t_internacao_alta, não há como contar por dia
                dias_rel, relatorios, erro_relatorios = [], [], True
            else:
                dias_rel, relatorios, erro_relatorios = serie_por_dia(
                    conn,
                    SQL_RELATORIOS_POR_DIA.replace(MARCADOR_MOMENTO_RELATORIO, momento),
                    parametros,
                )
            dias, altas, erro_altas = serie_por_dia(conn, SQL_ALTAS_POR_DIA, parametros)
    except ERROS_BANCO:
        app.logger.exception("Falha no dashboard")
        return jsonify({"erro": "Falha ao consultar indicadores"}), 503

    return jsonify({
        "inicio": parametros["inicio"].isoformat(),
        "fim": parametros["fim"].isoformat(),
        "dias": dias or dias_rel,
        "relatorios_por_dia": relatorios,
        "altas_por_dia": altas,
        "erro_relatorios": erro_relatorios,
        "erro_altas": erro_altas,
    })


# ---------------------------------------------------------------- relatórios
def minutos_entre(inicio, fim):
    """Minutos de inicio a fim; None se faltar um dos dois ou der negativo."""
    if inicio is None or fim is None:
        return None
    minutos = (fim - inicio).total_seconds() / 60
    return minutos if minutos >= 0 else None


def tempo_medio(valores):
    validos = [v for v in valores if v is not None]
    return {
        "media_minutos": round(sum(validos) / len(validos), 1) if validos else None,
        "quantidade": len(validos),
    }


def leito_exibido(linha):
    """'enfermaria.leito', como no painel (consultas do painel trazem separados)."""
    if linha["enfermaria"] and linha["leito"]:
        return f"{linha['enfermaria']}.{linha['leito']}"
    return linha["leito"]


def _iso(valor):
    return valor.isoformat() if valor is not None else None


def _total(registros):
    """Total real das consultas com COUNT(*) OVER () (antes do LIMIT)."""
    return registros[0]["total"] if registros else 0


def consultar_relatorios(conn, parametros):
    """Linhas da tela de Relatórios, direto do banco.

    O período vale para o histórico (altas do período, para os cards e a lista
    com nova ocupação). As pendências (não efetivadas e sem nova ocupação) são
    a situação atual, com as mesmas consultas do painel e só os filtros de
    clínica e leito.
    """
    pendencias = {
        "limite": LIMITE_LINHAS_RELATORIO,
        "clinica": parametros["clinica"],
        "leito": parametros["leito"],
    }
    momento = momento_relatorio(conn)
    disponivel = momento != "NULL::timestamp"
    cte = (
        CTE_RELATORIO.replace(MARCADOR_MOMENTO_RELATORIO, momento)
        if disponivel else CTE_RELATORIO_VAZIA
    )

    periodo = conn.execute(
        SQL_TEMPOS_ALTA.replace(MARCADOR_CTE_RELATORIO, cte), parametros
    ).fetchall()

    nao_efetivadas = conn.execute(
        SQL_RELATORIOS_ALTA.replace(MARCADOR_MOMENTO_RELATORIO, momento),
        pendencias,
    ).fetchall() if disponivel else []

    sem_ocupacao = conn.execute(SQL_ALTAS_EFETIVADAS, pendencias).fetchall()
    relatorio_de = {}
    if disponivel and sem_ocupacao:
        relatorio_de = {
            r["isn_internacao"]: r["data_hora"]
            for r in conn.execute(
                SQL_RELATORIO_DAS_INTERNACOES.replace(
                    MARCADOR_MOMENTO_RELATORIO, momento),
                {"internacoes": [l["isn_internacao"] for l in sem_ocupacao]},
            )
        }

    return {
        "periodo": periodo,
        "nao_efetivadas": nao_efetivadas,
        "sem_ocupacao": sem_ocupacao,
        "relatorio_de": relatorio_de,
        "disponivel": disponivel,
    }


def cards_tempos(periodo):
    """Tempos médios do período (todas as altas, não só as da lista)."""
    return {
        "relatorio_alta": tempo_medio(
            minutos_entre(l["relatorio"], l["alta"]) for l in periodo),
        "alta_ocupacao": tempo_medio(
            minutos_entre(l["alta"], l["nova_ocupacao"]) for l in periodo),
        "relatorio_ocupacao": tempo_medio(
            minutos_entre(l["relatorio"], l["nova_ocupacao"]) for l in periodo),
    }


def linha_com_ocupacao(l):
    minutos = minutos_entre(l["relatorio"], l["nova_ocupacao"])
    return {
        "isn_internacao": l["isn_internacao"],
        "prontuario": l["prontuario"],
        "clinica": l["clinica"],
        "leito": l["leito"],
        "relatorio": _iso(l["relatorio"]),
        "alta": _iso(l["alta"]),
        "nova_ocupacao": _iso(l["nova_ocupacao"]),
        "minutos_relatorio_ocupacao": round(minutos) if minutos is not None else None,
    }


def linha_sem_ocupacao(l, relatorio):
    return {
        "isn_internacao": int(l["isn_internacao"]),
        "prontuario": l["prontuario"],
        "clinica": l["clinica"],
        "leito": leito_exibido(l),
        "relatorio": _iso(relatorio),
        "alta": _iso(l["data_hora"]),
        "nova_ocupacao": None,
        "minutos_relatorio_ocupacao": None,
    }


def linha_nao_efetivada(l):
    return {
        "isn_internacao": int(l["isn_internacao"]),
        "prontuario": l["prontuario"],
        "clinica": l["clinica"],
        "leito": leito_exibido(l),
        "relatorio": _iso(l["data_hora"]),
    }


@app.route("/api/relatorios")
@requer_acesso("relatorios")
def api_relatorios():
    parametros = filtros_periodo()

    try:
        with config_nir.conectar("hospital") as conn:
            dados = consultar_relatorios(conn, parametros)
    except ERROS_BANCO:
        app.logger.exception("Falha no relatório de tempos")
        return jsonify({"erro": "Falha ao consultar o relatório"}), 503

    # Histórico do período: só as altas cujo leito já foi ocupado de novo.
    com_ocupacao = [l for l in dados["periodo"] if l["nova_ocupacao"] is not None]
    sem_ocupacao, nao_efetivadas = dados["sem_ocupacao"], dados["nao_efetivadas"]

    return jsonify({
        "cards": cards_tempos(dados["periodo"]),
        "efetivadas_sem_ocupacao": [
            linha_sem_ocupacao(l, dados["relatorio_de"].get(l["isn_internacao"]))
            for l in sem_ocupacao
        ],
        "total_efetivadas_sem_ocupacao": _total(sem_ocupacao),
        "efetivadas_com_ocupacao": [
            linha_com_ocupacao(l) for l in com_ocupacao[:LIMITE_LINHAS_RELATORIO]
        ],
        "total_efetivadas_com_ocupacao": len(com_ocupacao),
        "nao_efetivadas": [linha_nao_efetivada(l) for l in nao_efetivadas],
        "total_nao_efetivadas": _total(nao_efetivadas),
        "relatorio_disponivel": dados["disponivel"],
    })


@app.route("/api/voz")
def api_voz():
    """Áudio (MP3) de uma chamada do painel, com voz neural."""
    texto = request.args.get("texto", "").strip()
    if not texto or len(texto) > voz.TAMANHO_MAXIMO:
        abort(400)
    # Rota pública: só fala as chamadas do próprio painel, nunca texto livre
    # (senão qualquer um usaria o servidor para gerar voz no serviço externo).
    if not painel.fala_permitida(texto):
        abort(403)

    try:
        audio = voz.sintetizar(texto)
    except Exception:
        # Sem internet ou serviço fora: o painel cai para a voz do navegador.
        app.logger.exception("Falha ao gerar a voz")
        return jsonify({"erro": "Voz indisponível"}), 503

    return Response(
        audio,
        mimetype="audio/mpeg",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.route("/saude")
def saude():
    """Verificação de vida para o Docker (não consulta os bancos)."""
    return jsonify({"status": "ok"})


# Na subida o banco do sistema pode ainda não estar pronto (servidor
# reiniciando): tenta de novo por alguns minutos, em segundo plano.
TENTATIVAS_INICIO = 30
ESPERA_INICIO = 10  # segundos


def _preparar_banco_sistema():
    for tentativa in range(1, TENTATIVAS_INICIO + 1):
        try:
            inicializar_banco()
            return
        except (psycopg.Error, config_nir.ConfiguracaoAusente) as erro:
            app.logger.warning(
                "Banco do sistema indisponível (tentativa %s de %s): %s",
                tentativa, TENTATIVAS_INICIO, erro,
            )
            time.sleep(ESPERA_INICIO)
    app.logger.error("Banco do sistema não respondeu; tabelas não verificadas.")


def iniciar():
    """Prepara a subida (python app.py e wsgi.py)."""
    # No Docker: a senha do PostgreSQL do compose, antes de o serviço db subir
    # (ele espera o NIR ficar saudável para ler o arquivo).
    config_nir.garantir_senha_banco_local()

    # Sem banco configurado o servidor sobe do mesmo jeito: o admin entra
    # (primeiro acesso), define a senha e configura as conexões; ao salvar o
    # banco do sistema, o banco, o schema e as tabelas são criados.
    if config_nir.configurado("sistema"):
        threading.Thread(
            target=_preparar_banco_sistema, name="preparar-banco", daemon=True
        ).start()


if __name__ == "__main__":
    iniciar()
    app.run(
        host="0.0.0.0",
        port=int(os.getenv("PORT", "5005")),
        debug=False,
    )
