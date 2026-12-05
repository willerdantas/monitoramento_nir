
let vozAtiva = false;
// Igual a FRASE_TESTE_VOZ em app.py (a /api/voz só aceita frases conhecidas).
const FRASE_TESTE_VOZ = "Chamada por voz ativada.";

// Tela da esquerda: mostra as chamadas novas, uma por vez, na ordem em que
// aconteceram (mesmo tempo da barra em nir.css). Cada registro é chamado uma
// vez só; sem novidade, a última chamada fica na tela.
const TEMPO_DESTAQUE = 8000;
const chamadosVistos = new Set();
let filaChamadas = [];
let chamadaAtual = null;
let temporizador = null;
let primeiraCarga = true;

const el = (id) => document.getElementById(id);

function atualizarRelogio() {
    el("clock").textContent = new Date().toLocaleString("pt-BR");
}

function escapar(valor) {
    return String(valor ?? "").replace(/[&<>"']/g, caractere => ({
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;"
    })[caractere]);
}

// Voz: áudio neural gerado no servidor (/api/voz, ver voz.py), tocado em
// fila para nenhuma chamada cortar a outra. Se o servidor falhar, usa a voz
// do navegador, escolhendo a mais natural disponível.
let filaVoz = Promise.resolve();
let geracaoVoz = 0;     // muda ao desativar: descarta o que estava na fila
let audioAtual = null;

function falar(texto) {
    if (!vozAtiva) {
        return;
    }

    const geracao = geracaoVoz;
    filaVoz = filaVoz.then(() => {
        if (geracao !== geracaoVoz) {
            return;
        }
        return tocarAudio(texto).catch(() => falarNavegador(texto));
    });
}

function tocarAudio(texto) {
    return new Promise((resolve, reject) => {
        const audio = new Audio("/api/voz?texto=" + encodeURIComponent(texto));
        audioAtual = audio;
        audio.onended = resolve;
        audio.onerror = reject;
        audio.play().catch(reject);
    });
}

function melhorVozNavegador() {
    const vozes = window.speechSynthesis.getVoices().filter(v =>
        v.lang.replace("_", "-").toLowerCase().startsWith("pt-br")
    );
    return vozes.find(v => /natural|neural|online/i.test(v.name))
        || vozes.find(v => /google/i.test(v.name))
        || vozes[0]
        || null;
}

function falarNavegador(texto) {
    return new Promise(resolve => {
        if (!("speechSynthesis" in window)) {
            resolve();
            return;
        }
        const mensagem = new SpeechSynthesisUtterance(texto);
        mensagem.lang = "pt-BR";
        mensagem.voice = melhorVozNavegador();
        mensagem.onend = resolve;
        mensagem.onerror = resolve;
        window.speechSynthesis.speak(mensagem);
    });
}

function calarVoz() {
    geracaoVoz++;
    filaVoz = Promise.resolve();
    audioAtual?.pause();
    if ("speechSynthesis" in window) {
        window.speechSynthesis.cancel();
    }
}

function nomeLeito(item) {
    // Na tela: "Leito enfermaria.leito" (ex.: Leito 403.02).
    if (!item.leito) {
        return "Leito não informado";
    }
    return "Leito " + (item.enfermaria ? `${item.enfermaria}.${item.leito}` : item.leito);
}

function nomeStatus(item) {
    return item.efetivada ? "Alta efetivada" : "Relatório de alta";
}

function formatarDataHora(iso) {
    // "2026-10-23T11:20:00" -> "23/10 11:20" (sem passar por Date, por causa do fuso)
    if (!iso) {
        return "";
    }
    const [data, hora = ""] = String(iso).split("T");
    const [, mes, dia] = data.split("-");
    const horaMinuto = hora.slice(0, 5);
    // Sem hora válida no banco o horário vem à meia-noite: mostra só a data.
    return horaMinuto && horaMinuto !== "00:00"
        ? `${dia}/${mes} ${horaMinuto}`
        : `${dia}/${mes}`;
}

function chave(item) {
    // A alta efetivada é um movimento de leito; o relatório, uma internação.
    return item.efetivada
        ? "E" + item.isn_internacao_leito
        : "R" + item.isn_internacao;
}

function desenharLista(id, registros, efetivada, falhou = false) {
    const lista = el(id);

    if (!registros.length) {
        // Lista vazia por erro na consulta não é "nenhum registro": avisa.
        lista.innerHTML = falhou
            ? '<p class="vazio">Lista indisponível: falha na consulta à base hospitalar.</p>'
            : '<p class="vazio">Nenhum registro disponível.</p>';
        lista.style.animation = "none";
        return;
    }

    const html = registros.map((item, indice) => `
        <article class="paciente" data-chave="${escapar(chave({ ...item, efetivada }))}">
            <b>${String(indice + 1).padStart(2, "0")}</b>

            <div>
                <strong>${escapar(nomeLeito(item))}</strong>

                <small>
                    ${escapar(item.clinica || "Clínica não informada")}
                    ${item.data_hora
                        ? "· " + escapar(formatarDataHora(item.data_hora))
                        : ""}
                    ${efetivada && item.destino
                        ? "· " + escapar(item.destino)
                        : ""}
                </small>
            </div>
        </article>
    `).join("");

    lista.innerHTML = html;

    // Só rola quando não cabe no quadro; a segunda cópia fecha o laço infinito.
    if (lista.scrollHeight <= lista.parentElement.clientHeight) {
        lista.style.animation = "none";
        return;
    }
    lista.innerHTML = html + html;
    lista.style.animation = "";
    lista.style.animationDuration =
        Math.max(16, registros.length * 5) + "s";
}

function desenharDestaque() {
    const corpo = el("tela-corpo");
    const item = chamadaAtual;

    if (!item) {
        corpo.innerHTML = '<p class="vazio">Nenhuma alta no momento.</p>';
        atualizarFila();
        marcarEmDestaque(null);
        return;
    }

    corpo.innerHTML = `
        <span class="etiqueta ${item.efetivada ? "efetivada" : ""}">
            ${nomeStatus(item)}
        </span>

        <strong class="tela-paciente">${escapar(nomeLeito(item))}</strong>

        <dl class="tela-dados">
            <div>
                <dt>Clínica</dt>
                <dd>${escapar(item.clinica || "Não informada")}</dd>
            </div>
            <div>
                <dt>Horário</dt>
                <dd>${escapar(formatarDataHora(item.data_hora) || "—")}</dd>
            </div>
            ${item.efetivada ? `
            <div>
                <dt>Destino</dt>
                <dd>${escapar(item.destino || "Não informado")}</dd>
            </div>` : ""}
        </dl>
    `;

    atualizarFila();
    marcarEmDestaque(chave(item));

    // Reinicia a animação de entrada.
    corpo.style.animation = "none";
    void corpo.offsetWidth;
    corpo.style.animation = "";
}

function atualizarFila() {
    // A barra só anda quando há outra chamada esperando a vez.
    const barra = el("tela-barra");
    const esperando = filaChamadas.length;

    el("tela-posicao").textContent = esperando
        ? `+${esperando} aguardando`
        : (chamadaAtual ? "Última chamada" : "");

    barra.parentElement.classList.toggle("parada", !esperando);
    barra.style.animation = "none";
    void barra.offsetWidth;
    barra.style.animation = "";
}

function marcarEmDestaque(chaveAtual) {
    // Destaca, nas listagens, o registro que está na tela da esquerda.
    for (const linha of document.querySelectorAll(".paciente")) {
        linha.classList.toggle("em-destaque", linha.dataset.chave === chaveAtual);
    }
}

function anunciar(item) {
    // A frase vem pronta do servidor (app.py, frase_chamada): clínica, leito
    // e status, sem enfermaria, horário nem destino. A /api/voz só aceita
    // essas frases.
    if (item.fala) {
        falar(item.fala);
    }
}

function proximaChamada() {
    temporizador = null;

    if (!filaChamadas.length) {
        atualizarFila();
        return;
    }

    chamadaAtual = filaChamadas.shift();
    desenharDestaque();
    anunciar(chamadaAtual);
    temporizador = setTimeout(proximaChamada, TEMPO_DESTAQUE);
}

function registrarChamadas(dados) {
    const todos = [
        ...(dados.relatorio_alta || []).map(i => ({ ...i, efetivada: false })),
        ...(dados.altas_efetivadas || []).map(i => ({ ...i, efetivada: true })),
    ];

    // Do mais antigo para o mais recente; sem horário conta como o mais antigo.
    todos.sort((a, b) =>
        String(a.data_hora || "").localeCompare(String(b.data_hora || ""))
    );

    if (primeiraCarga) {
        // Ao abrir o painel não chama nada: o que já existe só fica
        // registrado, e a tela mostra o registro mais recente.
        primeiraCarga = false;
        todos.forEach(item => chamadosVistos.add(chave(item)));
        chamadaAtual = todos[todos.length - 1] || null;
        desenharDestaque();
        return;
    }

    // Registro que saiu da lista (ex.: leito interditado) é esquecido: se
    // voltar (leito liberado), é chamado de novo. Lista com erro na consulta
    // vem vazia e não conta como saída.
    const presentes = new Set(todos.map(chave));
    for (const vista of [...chamadosVistos]) {
        const daLista = vista.startsWith("E")
            ? !dados.erro_altas_efetivadas
            : !dados.erro_relatorio_alta;
        if (daLista && !presentes.has(vista)) {
            chamadosVistos.delete(vista);
        }
    }

    for (const item of todos) {
        if (!chamadosVistos.has(chave(item))) {
            chamadosVistos.add(chave(item));
            filaChamadas.push(item);
        }
    }

    if (!temporizador) {
        proximaChamada();
    } else {
        atualizarFila();
    }
}

// O servidor consulta a base hospitalar sozinho (app.py, monitor de chamadas);
// o painel pergunta a cada INTERVALO_VERIFICACAO se a versão mudou. Sem
// mudança vem 204 e nada é redesenhado; com mudança, as listas são refeitas
// e cada movimentação nova (relatório de alta ou alta efetivada) é chamada.
const INTERVALO_VERIFICACAO = 3000;
let versaoAtual = null;
let consultando = false;

async function atualizarPainel() {
    if (consultando) {
        return;
    }
    consultando = true;
    try {
        const url = versaoAtual
            ? `/api/chamadas?versao=${encodeURIComponent(versaoAtual)}`
            : "/api/chamadas";
        const resposta = await fetch(url, { cache: "no-store" });

        if (resposta.status === 204) {
            el("status").textContent =
                "Atualizado às " + new Date().toLocaleTimeString("pt-BR");
            return;
        }
        if (!resposta.ok) {
            throw new Error("Erro HTTP " + resposta.status);
        }

        const dados = await resposta.json();
        versaoAtual = dados.versao;

        desenharLista("list1", dados.relatorio_alta || [], false,
                      dados.erro_relatorio_alta);
        desenharLista("list2", dados.altas_efetivadas || [], true,
                      dados.erro_altas_efetivadas);

        // Totais reais (as listas trazem só os registros mais recentes).
        el("n1").textContent = dados.total_relatorio_alta ?? 0;
        el("n2").textContent = dados.total_altas_efetivadas ?? 0;

        registrarChamadas(dados);

        // As listas foram refeitas: devolve o destaque ao registro da tela.
        marcarEmDestaque(chamadaAtual ? chave(chamadaAtual) : null);

        let status = "Atualizado às " + new Date().toLocaleTimeString("pt-BR");
        if (dados.erro_relatorio_alta) {
            status += " · Relatórios de alta indisponíveis";
        }
        if (dados.erro_altas_efetivadas) {
            status += " · Altas efetivadas indisponíveis";
        }
        if (dados.falha_atualizacao) {
            status += " · Sem resposta da base hospitalar, mostrando os últimos dados";
        }
        el("status").textContent = status;

    } catch (erro) {
        console.error("Falha ao atualizar o painel:", erro);

        el("status").textContent =
            "Não foi possível consultar os dados. Tentando novamente.";
    } finally {
        consultando = false;
    }
}

el("voice")?.addEventListener("click", () => {
    vozAtiva = !vozAtiva;

    el("voice").textContent = vozAtiva
        ? "Desativar voz"
        : "Ativar voz";

    if (vozAtiva) {
        // Teste da voz: chama o último registro (o que está no destaque).
        falar(FRASE_TESTE_VOZ);
        if (chamadaAtual) {
            anunciar(chamadaAtual);
        }
    } else {
        calarVoz();
    }
});

el("full")?.addEventListener("click", async () => {
    try {
        if (!document.fullscreenElement) {
            // A página inteira, para manter o cabeçalho visível.
            await document.documentElement.requestFullscreen();
        } else {
            await document.exitFullscreen();
        }
    } catch (erro) {
        console.error("Não foi possível ativar tela cheia:", erro);
    }
});

atualizarRelogio();
setInterval(atualizarRelogio, 1000);
atualizarPainel();
setInterval(atualizarPainel, INTERVALO_VERIFICACAO);
