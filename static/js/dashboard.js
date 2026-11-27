/* Dashboard: cards e gráficos por dia. Filtros em filtros.js; gráficos em
   graficos.js (graficoPorDia). */

let graficoRelatorios = null;
let graficoAltas = null;

function soma(valores) {
    return valores.reduce((a, b) => a + b, 0);
}

function aviso(id, texto) {
    const el = document.getElementById(id);
    el.textContent = texto;
    el.hidden = !texto;
}

async function atualizar(url) {
    document.body.classList.add("carregando");
    try {
        const d = await buscar(url);

        document.getElementById("m1").textContent =
            d.erro_relatorios ? "Indisponível" : fmtNum(soma(d.relatorios_por_dia));
        document.getElementById("m2").textContent =
            d.erro_altas ? "Indisponível" : fmtNum(soma(d.altas_por_dia));
        document.getElementById("m3").textContent =
            d.erro_altas ? "Indisponível" : fmtNum(calcularMedia(d.altas_por_dia));

        aviso("aviso-relatorios", d.erro_relatorios
            ? "Relatórios de alta indisponíveis nesta base hospitalar." : "");
        aviso("aviso-altas", d.erro_altas
            ? "Não foi possível consultar as altas." : "");

        graficoRelatorios = graficoPorDia(
            document.getElementById("grafico-relatorios"), graficoRelatorios,
            d.erro_relatorios ? [] : d.dias, d.erro_relatorios ? [] : d.relatorios_por_dia,
            "#F3A133", "Relatórios de alta"
        );
        graficoAltas = graficoPorDia(
            document.getElementById("grafico-altas"), graficoAltas,
            d.erro_altas ? [] : d.dias, d.erro_altas ? [] : d.altas_por_dia,
            "#00A1A2", "Altas efetivadas"
        );
    } catch (erro) {
        console.error("Falha ao atualizar o dashboard:", erro);
        for (const id of ["m1", "m2", "m3"]) {
            document.getElementById(id).textContent = "Indisponível";
        }
    } finally {
        document.body.classList.remove("carregando");
    }
}

iniciarFiltros(atualizar);
