/* Relatórios: tempos médios (cards) e as listas de altas do período (não
   efetivadas; efetivadas sem e com nova ocupação do leito). Cada coluna tem
   um botão de seta para ordenar a lista. Filtros em filtros.js. */

function formatarDataHora(iso) {
    // "2026-10-23T11:20:00" -> "23/10/2026 11:20" (sem Date, por causa do fuso)
    if (!iso) {
        return "—";
    }
    const [data, hora = ""] = iso.split("T");
    const [ano, mes, dia] = data.split("-");
    return `${dia}/${mes}/${ano} ${hora.slice(0, 5)}`.trim();
}

function minutosParaTexto(minutos) {
    // 593.3 -> "≈ 9h 53min"
    const total = Math.round(minutos);
    const horas = Math.floor(total / 60);
    const resto = total % 60;
    return horas ? `≈ ${horas}h ${String(resto).padStart(2, "0")}min` : `≈ ${resto}min`;
}

function mostrarCard(id, card, disponivel) {
    const valor = document.getElementById(id);
    const detalhe = document.getElementById(id + "-detalhe");

    if (!disponivel) {
        valor.textContent = "Indisponível";
        detalhe.textContent = "sem data do relatório de alta";
        return;
    }
    if (card.media_minutos === null) {
        valor.textContent = "—";
        detalhe.textContent = "sem registros no período";
        return;
    }
    valor.textContent = Math.round(card.media_minutos).toLocaleString("pt-BR") + " min";
    detalhe.textContent =
        `${minutosParaTexto(card.media_minutos)} · ${card.quantidade.toLocaleString("pt-BR")} altas`;
}

// ------------------------------------------------------------ tabelas

// tipo define como o valor aparece e como é ordenado
const COLUNA = {
    clinica: { campo: "clinica", rotulo: "Clínica", tipo: "texto" },
    leito: { campo: "leito", rotulo: "Leito", tipo: "texto" },
    internacao: { campo: "isn_internacao", rotulo: "Internação", tipo: "numero", codigo: true },
    prontuario: { campo: "prontuario", rotulo: "Prontuário", tipo: "texto" },
    relatorio: { campo: "relatorio", rotulo: "Relatório de alta", tipo: "data" },
    alta: { campo: "alta", rotulo: "Alta efetivada", tipo: "data" },
    ocupacao: { campo: "nova_ocupacao", rotulo: "Nova ocupação", tipo: "data" },
    minutos: { campo: "minutos_relatorio_ocupacao",
               rotulo: "Relatório → nova ocupação (min)", tipo: "numero" },
};

function formatarValor(valor, coluna) {
    if (valor === null || valor === undefined || valor === "") {
        return "—";
    }
    if (coluna.tipo === "data") {
        return formatarDataHora(valor);
    }
    if (coluna.tipo === "numero" && !coluna.codigo) {
        return Number(valor).toLocaleString("pt-BR");
    }
    return String(valor);   // texto e códigos (internação, sem separador de milhar)
}

function comparar(a, b, tipo) {
    if (tipo === "numero") {
        return Number(a) - Number(b);
    }
    if (tipo === "data") {
        return String(a).localeCompare(String(b));   // ISO: ordem de texto = ordem de data
    }
    // texto com números ("02", "10", "EXT01") na ordem natural
    return String(a).localeCompare(String(b), "pt-BR", { numeric: true, sensitivity: "base" });
}

function criarTabela(idTabela, idTotal, colunas, textoVazio) {
    const tabela = document.getElementById(idTabela);
    let linhas = [];
    let ordem = { campo: null, direcao: 1 };

    function cabecalho() {
        return `<thead><tr>${colunas.map(c => {
            const ativa = ordem.campo === c.campo;
            const seta = ativa ? (ordem.direcao === 1 ? "▲" : "▼") : "↕";
            const titulo = `Ordenar por ${c.rotulo}` +
                (ativa ? (ordem.direcao === 1 ? " (decrescente)" : " (crescente)") : "");
            return `<th class="${c.tipo === "numero" ? "numero" : ""}"
                        aria-sort="${ativa ? (ordem.direcao === 1 ? "ascending" : "descending") : "none"}">
                <button type="button" class="ordenar ${ativa ? "ativa" : ""}"
                        data-campo="${c.campo}" title="${titulo}">
                    ${escapar(c.rotulo)} <span class="seta" aria-hidden="true">${seta}</span>
                </button>
            </th>`;
        }).join("")}</tr></thead>`;
    }

    function linhasOrdenadas() {
        if (!ordem.campo) {
            return linhas;  // ordem da API: mais recentes primeiro
        }
        const coluna = colunas.find(c => c.campo === ordem.campo);
        return [...linhas].sort((a, b) => {
            const va = a[ordem.campo];
            const vb = b[ordem.campo];
            const vazioA = va === null || va === undefined || va === "";
            const vazioB = vb === null || vb === undefined || vb === "";
            if (vazioA || vazioB) {
                return vazioA === vazioB ? 0 : (vazioA ? 1 : -1);  // vazios sempre no fim
            }
            return comparar(va, vb, coluna.tipo) * ordem.direcao;
        });
    }

    function corpo(conteudo) {
        tabela.innerHTML = cabecalho() + `<tbody>${conteudo}</tbody>`;
    }

    function desenhar() {
        if (!linhas.length) {
            corpo(`<tr><td colspan="${colunas.length}" class="dica">${textoVazio}</td></tr>`);
            return;
        }
        corpo(linhasOrdenadas().map(l => `<tr>${colunas.map(c =>
            `<td class="${c.tipo === "numero" ? "numero" : ""}">${escapar(formatarValor(l[c.campo], c))}</td>`
        ).join("")}</tr>`).join(""));
    }

    tabela.addEventListener("click", evento => {
        const botao = evento.target.closest("button.ordenar");
        if (!botao) {
            return;
        }
        const campo = botao.dataset.campo;
        ordem = ordem.campo === campo
            ? { campo, direcao: -ordem.direcao }
            : { campo, direcao: 1 };
        desenhar();
    });

    return {
        mostrar(novasLinhas, total) {
            linhas = novasLinhas;
            document.getElementById(idTotal).textContent = total > linhas.length
                ? `Mostrando ${linhas.length.toLocaleString("pt-BR")} de ${total.toLocaleString("pt-BR")}`
                : `${total.toLocaleString("pt-BR")} altas`;
            desenhar();
        },
        mensagem(texto) {
            linhas = [];
            document.getElementById(idTotal).textContent = "";
            corpo(`<tr><td colspan="${colunas.length}" class="dica">${texto}</td></tr>`);
        },
    };
}

const tabelaNaoEfetivadas = criarTabela(
    "tabela-nao-efetivadas", "total-nao-efetivadas",
    [COLUNA.clinica, COLUNA.leito, COLUNA.internacao, COLUNA.prontuario, COLUNA.relatorio],
    "Nenhuma alta pendente de efetivação no período."
);
const tabelaSemOcupacao = criarTabela(
    "tabela-sem-ocupacao", "total-sem-ocupacao",
    [COLUNA.clinica, COLUNA.leito, COLUNA.internacao, COLUNA.prontuario, COLUNA.relatorio, COLUNA.alta],
    "Nenhuma alta efetivada aguardando nova ocupação."
);
const tabelaComOcupacao = criarTabela(
    "tabela-com-ocupacao", "total-com-ocupacao",
    [COLUNA.clinica, COLUNA.leito, COLUNA.internacao, COLUNA.prontuario, COLUNA.relatorio, COLUNA.alta,
     COLUNA.ocupacao, COLUNA.minutos],
    "Nenhuma alta efetivada com nova ocupação no período."
);
const TABELAS = [tabelaNaoEfetivadas, tabelaSemOcupacao, tabelaComOcupacao];

// ------------------------------------------------------------ atualização

async function atualizar(url) {
    document.body.classList.add("carregando");
    try {
        const d = await buscar(url);

        mostrarCard("t1", d.cards.relatorio_alta, d.relatorio_disponivel);
        mostrarCard("t2", d.cards.alta_ocupacao, true);
        mostrarCard("t3", d.cards.relatorio_ocupacao, d.relatorio_disponivel);

        const aviso = document.getElementById("aviso-relatorio");
        aviso.hidden = d.relatorio_disponivel;
        aviso.textContent = d.relatorio_disponivel ? ""
            : "A data do relatório de alta não está disponível nesta base hospitalar " +
              "(t_internacao_alta): as altas não efetivadas e os tempos que dependem " +
              "do relatório ficam indisponíveis.";

        if (d.relatorio_disponivel) {
            tabelaNaoEfetivadas.mostrar(d.nao_efetivadas, d.total_nao_efetivadas);
        } else {
            tabelaNaoEfetivadas.mensagem("Indisponível: depende da data do relatório de alta.");
        }
        tabelaSemOcupacao.mostrar(d.efetivadas_sem_ocupacao, d.total_efetivadas_sem_ocupacao);
        tabelaComOcupacao.mostrar(d.efetivadas_com_ocupacao, d.total_efetivadas_com_ocupacao);
    } catch (erro) {
        console.error("Falha ao atualizar o relatório:", erro);
        for (const id of ["t1", "t2", "t3"]) {
            document.getElementById(id).textContent = "Indisponível";
        }
        TABELAS.forEach(t => t.mensagem("Não foi possível consultar os dados."));
    } finally {
        document.body.classList.remove("carregando");
    }
}

TABELAS.forEach(t => t.mensagem("Carregando…"));
iniciarFiltros(atualizar);
