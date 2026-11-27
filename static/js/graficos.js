/* Gráficos de colunas por dia do dashboard (Chart.js, carregar depois dele).
   Adaptado do tendencia.js do projeto_painel:
   - o valor de cada coluna fica dentro da coluna;
   - linhas de média e mediana, com o valor da média escrito à esquerda e o
     da mediana à direita. */

// número no formato brasileiro (até 2 casas)
const fmtNum = n => (n === null || n === undefined || isNaN(n)) ? "—"
    : Number(n).toLocaleString("pt-BR", { maximumFractionDigits: 2 });

function calcularMedia(valores) {
    const nums = valores.filter(v => typeof v === "number" && !isNaN(v));
    return nums.length ? nums.reduce((a, b) => a + b, 0) / nums.length : null;
}

function calcularMediana(valores) {
    const nums = valores.filter(v => typeof v === "number" && !isNaN(v))
        .sort((a, b) => a - b);
    if (!nums.length) {
        return null;
    }
    const meio = Math.floor(nums.length / 2);
    return nums.length % 2 ? nums[meio] : (nums[meio - 1] + nums[meio]) / 2;
}

const COR_MEDIA = "#EB600A";
const COR_MEDIANA = "#2E758C";

// Linhas de média e mediana: datasets do tipo linha, com o lado onde o valor
// é escrito (ladoRotulo). Ficam de fora dos valores das colunas.
function linhasMediaMediana(qtd, media, mediana) {
    const base = {
        type: "line", backgroundColor: "transparent", borderWidth: 2.5,
        pointRadius: 0, pointHoverRadius: 0, tension: 0, fill: false, order: 0,
    };
    return [
        { ...base, label: "Média", valorLinha: media, ladoRotulo: "esquerda",
          data: media === null ? [] : Array(qtd).fill(media),
          borderColor: COR_MEDIA, borderDash: [6, 4] },
        { ...base, label: "Mediana", valorLinha: mediana, ladoRotulo: "direita",
          data: mediana === null ? [] : Array(qtd).fill(mediana),
          borderColor: COR_MEDIANA, borderDash: [2, 3] },
    ];
}

function textoComContorno(ctx, texto, x, y, cor) {
    // contorno branco: o texto continua legível sobre colunas e linhas
    ctx.lineWidth = 4;
    ctx.lineJoin = "round";
    ctx.strokeStyle = "rgba(255, 255, 255, .95)";
    ctx.strokeText(texto, x, y);
    ctx.fillStyle = cor;
    ctx.fillText(texto, x, y);
}

const rotulosDashboard = {
    id: "rotulosDashboard",
    afterDatasetsDraw(chart) {
        const ctx = chart.ctx;
        const area = chart.chartArea;
        ctx.save();

        chart.data.datasets.forEach((ds, i) => {
            if (!chart.isDatasetVisible(i)) {
                return;
            }
            const meta = chart.getDatasetMeta(i);

            // Valores das colunas: dentro, no meio (longe das linhas de média e
            // mediana, que passam perto do topo). Coluna baixa demais para o
            // texto: escreve logo acima dela.
            if (meta.type === "bar") {
                const tamanho = meta.data.length > 20 ? 11 : 13;
                ctx.font = `700 ${tamanho}px "DM Sans", sans-serif`;
                ctx.textAlign = "center";
                meta.data.forEach((el, j) => {
                    const valor = ds.data[j];
                    if (!valor) {
                        return;
                    }
                    const texto = fmtNum(valor);
                    const altura = el.base - el.y;
                    if (altura >= tamanho + 8 && ctx.measureText(texto).width <= el.width) {
                        ctx.textBaseline = "middle";
                        ctx.fillStyle = "#fff";
                        ctx.fillText(texto, el.x, (el.y + el.base) / 2);
                    } else {
                        ctx.textBaseline = "bottom";
                        textoComContorno(ctx, texto, el.x, el.y - 2, "#38464D");
                    }
                });
                return;
            }

            // Média à esquerda, mediana à direita: etiqueta branca com borda
            // na cor da linha, centrada sobre ela.
            if (ds.ladoRotulo && ds.valorLinha !== null && meta.data.length) {
                const texto = `${ds.label}: ${fmtNum(ds.valorLinha)}`;
                ctx.font = '700 13px "DM Sans", sans-serif';
                const largura = ctx.measureText(texto).width + 16;
                const altura = 22;
                const x = ds.ladoRotulo === "esquerda"
                    ? area.left + 4
                    : area.right - 4 - largura;
                const y = meta.data[0].y - altura / 2;

                ctx.beginPath();
                ctx.roundRect(x, y, largura, altura, 6);
                ctx.fillStyle = "#fff";
                ctx.fill();
                ctx.lineWidth = 2;
                ctx.strokeStyle = ds.borderColor;
                ctx.stroke();

                ctx.fillStyle = ds.borderColor;
                ctx.textAlign = "left";
                ctx.textBaseline = "middle";
                ctx.fillText(texto, x + 8, y + altura / 2 + 1);
            }
        });

        ctx.restore();
    },
};

Chart.register(rotulosDashboard);

// Gráfico de colunas por dia; recria o gráfico a cada chamada.
function graficoPorDia(canvas, anterior, dias, valores, cor, rotulo) {
    anterior?.destroy();

    const media = calcularMedia(valores);
    const mediana = calcularMediana(valores);
    const rotulosDias = dias.map(d => {
        const [, mes, dia] = d.split("-");
        return `${dia}/${mes}`;
    });

    return new Chart(canvas, {
        type: "bar",
        data: {
            labels: rotulosDias,
            datasets: [
                { label: rotulo, data: valores, backgroundColor: cor,
                  borderRadius: 4, order: 1 },
                ...linhasMediaMediana(dias.length, media, mediana),
            ],
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            animation: false,
            layout: { padding: { top: 24 } },
            plugins: {
                legend: { position: "bottom", labels: { usePointStyle: true } },
                tooltip: { mode: "index", intersect: false },
            },
            scales: {
                x: { grid: { display: false } },
                y: { beginAtZero: true, ticks: { precision: 0 } },
            },
        },
    });
}
