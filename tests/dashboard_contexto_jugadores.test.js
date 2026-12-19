const test = require("node:test");
const assert = require("node:assert/strict");
const { calcularMetricas, contextosPrepartido } = require("../dashboard-contexto-jugadores.js");

test("separa alineaciones, bajas y rendimiento por estado real", () => {
  const m = calcularMetricas(
    { competiciones: { a: { estado: "completo", jugadores_capturados: 20 }, b: { estado: "pendiente" }, c: { estado: "sin_datos_reintentable", jugadores_capturados: 0 } } },
    { fixtures: {
      "1": { alineacion: { estado: "disponible", datos: [{}] }, bajas: { estado: "sin_datos", datos: [] }, rendimiento_individual_estado: "disponible" },
      "2": { bajas: { estado: "disponible", datos: [{}] }, rendimiento_individual_estado: "sin_datos_reintentable" },
      "3": { alineacion: { estado: "sin_datos", datos: [] } }
    } },
    { registros: [] }
  );
  assert.equal(m.temporada.total, 3);
  assert.equal(m.temporada.completas, 1);
  assert.equal(m.temporada.pendientes, 1);
  assert.equal(m.temporada.sinDatos, 1);
  assert.equal(m.temporada.jugadores, 20);
  assert.equal(m.fixtures.alineaciones.disponible, 1);
  assert.equal(m.fixtures.alineaciones.sin_datos, 1);
  assert.equal(m.fixtures.alineaciones.no_consultado, 1);
  assert.equal(m.fixtures.bajas.disponible, 1);
  assert.equal(m.fixtures.bajas.sin_datos, 1);
  assert.equal(m.fixtures.bajas.no_consultado, 1);
  assert.equal(m.fixtures.rendimiento.disponible, 1);
  assert.equal(m.fixtures.rendimiento.sin_datos, 1);
  assert.equal(m.fixtures.rendimiento.no_consultado, 1);
});

test("solo considera contexto prepartido con captura y entrenamiento válidos", () => {
  const fila = {
    fecha: "2026-12-20T18:00:00Z",
    modelo_generado_en: "2026-12-19T10:00:00Z",
    contexto_capturado_en: "2026-12-19T10:00:00Z",
    modelo_entrenado_hasta: "2026-12-18T20:00:00Z",
    snapshot_contexto: { local: { estadisticas_temporada: { jugadores_con_minutos: 12 } } },
    resultados: { "Más de 1.5 goles": true },
    probabilidades_base: { "Más de 1.5 goles": 77.5 }
  };
  assert.equal(contextosPrepartido(fila).length, 1);
  const tarde = { ...fila, contexto_capturado_en: "2026-12-20T18:00:00Z" };
  assert.equal(contextosPrepartido(tarde).length, 0);
});

test("cuenta pares evaluables sin convertir mercados en partidos independientes", () => {
  const base = {
    fecha: "2026-12-20T18:00:00Z",
    modelo_generado_en: "2026-12-19T10:00:00Z",
    contexto_capturado_en: "2026-12-19T10:00:00Z",
    modelo_entrenado_hasta: "2026-12-18T20:00:00Z",
    snapshot_contexto: { bajas_verificadas: true },
    resultados: { A: true, B: false, C: "pendiente" },
    probabilidades_base: { A: 65, B: 44, C: 50 },
    probabilidades_experimentales: {}
  };
  const m = calcularMetricas({}, {}, { registros: [base] });
  assert.equal(m.backtest.conContexto, 1);
  assert.equal(m.backtest.cerradosConContexto, 1);
  assert.equal(m.backtest.pares, 2);
  assert.equal(m.backtest.experimentales, 0);
});


test("no clasifica contenedores vacíos como contexto tardío o inválido", () => {
  const m = calcularMetricas({}, {}, {
    registros: [
      { fecha: "2026-12-20T18:00:00Z", modelo_generado_en: "2026-12-19T10:00:00Z", snapshot_contexto: {}, observaciones_contexto: [] }
    ]
  });
  assert.equal(m.backtest.invalidos, 0);
});
