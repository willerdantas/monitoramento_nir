/* Filtros por clínica, leito e período (templates/_filtros.html), usados no
   Dashboard e em Relatórios. A página chama iniciarFiltros(aoFiltrar) e
   recebe, a cada filtragem, a URL de dados já com os parâmetros. */

function escapar(valor) {
    return String(valor ?? "").replace(/[&<>"']/g, c => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    })[c]);
}

async function buscar(url) {
    const resposta = await fetch(url, { cache: "no-store" });
    if (!resposta.ok) {
        throw new Error("Erro HTTP " + resposta.status);
    }
    return resposta.json();
}

function iniciarFiltros(aoFiltrar) {
    const form = document.getElementById("filtros");
    const clinica = document.getElementById("filtro-clinica");
    const leito = document.getElementById("filtro-leito");
    const inicio = document.getElementById("filtro-inicio");
    const fim = document.getElementById("filtro-fim");
    const urlFiltros = form.dataset.urlFiltros;
    const urlDados = form.dataset.urlDados;

    function opcoes(select, itens, textoTodos) {
        select.innerHTML = `<option value="">${textoTodos}</option>` +
            itens.map(i => `<option value="${i.id}">${escapar(i.nome)}</option>`).join("");
    }

    async function carregarClinicas() {
        try {
            const dados = await buscar(urlFiltros);
            opcoes(clinica, dados.clinicas, "Todas as clínicas");
        } catch (erro) {
            console.error("Falha ao carregar as clínicas:", erro);
        }
    }

    async function carregarLeitos() {
        opcoes(leito, [], clinica.value ? "Todos os leitos" : "Escolha a clínica");
        leito.disabled = !clinica.value;
        if (!clinica.value) {
            return;
        }
        try {
            const dados = await buscar(`${urlFiltros}?clinica=${encodeURIComponent(clinica.value)}`);
            opcoes(leito, dados.leitos, "Todos os leitos");
        } catch (erro) {
            console.error("Falha ao carregar os leitos:", erro);
        }
    }

    function filtrar() {
        const p = new URLSearchParams();
        for (const [nome, campo] of [["clinica", clinica], ["leito", leito],
                                     ["inicio", inicio], ["fim", fim]]) {
            if (campo.value && !campo.disabled) {
                p.set(nome, campo.value);
            }
        }
        aoFiltrar(`${urlDados}?${p}`);
    }

    form.addEventListener("submit", evento => {
        evento.preventDefault();
        filtrar();
    });

    form.addEventListener("reset", evento => {
        // Volta ao padrão: todas as clínicas, mês corrente.
        evento.preventDefault();
        clinica.value = "";
        inicio.value = inicio.defaultValue;
        fim.value = fim.defaultValue;
        carregarLeitos();
        filtrar();
    });

    clinica.addEventListener("change", carregarLeitos);

    carregarClinicas();
    filtrar();
}
