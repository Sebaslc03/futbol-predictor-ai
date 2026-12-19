(function (root) {
  "use strict";

  const URLS = {
    temporada: "https://raw.githubusercontent.com/Sebaslc03/futbol-predictor-ai/main/datos/estadisticas_jugadores_temporada.json",
    fixtures: "https://raw.githubusercontent.com/Sebaslc03/futbol-predictor-ai/main/datos/datos_jugadores.json",
    backtest: "https://raw.githubusercontent.com/Sebaslc03/futbol-predictor-ai/main/datos/backtest_contexto_jugadores.json"
  };

  function objeto(valor) {
    return valor && typeof valor === "object" && !Array.isArray(valor) ? valor : {};
  }

  function fecha(valor) {
    if (!valor) return null;
    const n = Date.parse(String(valor));
    return Number.isFinite(n) ? n : null;
  }

  function tieneDatos(valor) {
    return valor !== null && valor !== undefined && valor !== "" &&
      !(Array.isArray(valor) && valor.length === 0) &&
      !(typeof valor === "object" && !Array.isArray(valor) && Object.keys(valor).length === 0);
  }

  function contextoConDatos(contexto) {
    if (!contexto || typeof contexto !== "object") return false;
    if (["estadisticas_individuales_disponibles", "bajas_verificadas", "alineacion_verificada"]
      .some(k => contexto[k] === true)) return true;

    for (const lado of ["local", "visitante"]) {
      const equipo = objeto(contexto[lado]);
      const stats = objeto(equipo.estadisticas_temporada);
      if (Object.values(stats).some(tieneDatos)) return true;

      for (const bloqueNombre of ["bajas", "alineacion"]) {
        const bloque = objeto(equipo[bloqueNombre]);
        const jugadores = Array.isArray(bloque.jugadores) ? bloque.jugadores : [];
        if (bloque.estado === "disponible" &&
          ((bloque.cantidad !== null && bloque.cantidad !== undefined && bloque.cantidad !== 0) ||
           (bloque.titulares !== null && bloque.titulares !== undefined && bloque.titulares !== 0) ||
           (bloque.suplentes !== null && bloque.suplentes !== undefined && bloque.suplentes !== 0) ||
           jugadores.length > 0)) return true;
      }
    }
    return false;
  }

  function contextosPrepartido(fila) {
    const kickoff = fecha(fila.fecha);
    const generado = fecha(fila.modelo_generado_en);
    if (kickoff === null || generado === null || generado >= kickoff) return [];

    const candidatos = [];
    const inicial = fila.snapshot_contexto;
    if (inicial && typeof inicial === "object") {
      candidatos.push({
        capturado: fila.contexto_capturado_en,
        entrenado: fila.modelo_entrenado_hasta,
        contexto: inicial
      });
    }
    (Array.isArray(fila.observaciones_contexto) ? fila.observaciones_contexto : []).forEach(obs => {
      if (obs && typeof obs === "object") {
        candidatos.push({
          capturado: obs.capturado_en,
          entrenado: obs.modelo_entrenado_hasta,
          contexto: obs.contexto
        });
      }
    });

    return candidatos.filter(c => {
      const capturado = fecha(c.capturado);
      const entrenado = fecha(c.entrenado);
      return capturado !== null && entrenado !== null &&
        capturado < kickoff && entrenado < kickoff &&
        entrenado <= capturado && contextoConDatos(c.contexto);
    }).map(c => c.contexto);
  }

  function estadoConteo(registros, obtenerEstado) {
    const conteo = { disponible: 0, sin_datos: 0, no_consultado: 0, otros: 0 };
    registros.forEach(registro => {
      const estado = String(obtenerEstado(registro) || "no_consultado").toLowerCase();
      if (estado === "disponible") conteo.disponible++;
      else if (estado === "no_consultado" || estado === "no_registrado") conteo.no_consultado++;
      else if (estado === "sin_datos" || estado.startsWith("sin_datos_") || estado === "sin_datos_equipo") conteo.sin_datos++;
      else conteo.otros++;
    });
    return conteo;
  }

  function calcularMetricas(temporada, fixtures, backtest) {
    temporada = objeto(temporada);
    fixtures = objeto(fixtures);
    backtest = objeto(backtest);

    const equiposTemporada = Object.values(objeto(temporada.competiciones));
    const registrosFixtures = Object.values(objeto(fixtures.fixtures));
    const snapshots = Array.isArray(backtest.registros) ? backtest.registros : [];

    const alineaciones = estadoConteo(registrosFixtures, x => objeto(x.alineacion).estado);
    const bajas = estadoConteo(registrosFixtures, x => objeto(x.bajas).estado);
    const rendimiento = estadoConteo(registrosFixtures, x => x.rendimiento_individual_estado);

    const cerrados = snapshots.filter(fila => Object.values(objeto(fila.resultados)).some(v => typeof v === "boolean"));
    const conContexto = snapshots.filter(fila => contextosPrepartido(fila).length > 0);
    const cerradosConContexto = cerrados.filter(fila => contextosPrepartido(fila).length > 0);
    const pares = cerradosConContexto.reduce((total, fila) => {
      const resultados = objeto(fila.resultados);
      const base = objeto(fila.probabilidades_base);
      return total + Object.keys(resultados).filter(k =>
        typeof resultados[k] === "boolean" && typeof base[k] === "number" && Number.isFinite(base[k])
      ).length;
    }, 0);
    const experimentales = snapshots.reduce((total, fila) => {
      return total + Object.values(objeto(fila.probabilidades_experimentales))
        .filter(v => typeof v === "number" && Number.isFinite(v)).length;
    }, 0);
    const invalidos = snapshots.filter(fila => {
      const snapshot = objeto(fila.snapshot_contexto);
      const observaciones = Array.isArray(fila.observaciones_contexto) ? fila.observaciones_contexto : [];
      const tieneRegistroContexto = Object.keys(snapshot).length > 0 || observaciones.length > 0;
      return tieneRegistroContexto && contextosPrepartido(fila).length === 0;
    }).length;
    const pendientesContexto = snapshots.filter(fila =>
      !Object.values(objeto(fila.resultados)).some(v => typeof v === "boolean") &&
      contextosPrepartido(fila).length > 0
    ).length;

    const jugadores = equiposTemporada.reduce((total, x) => {
      const cantidad = Number(x.jugadores_capturados);
      return total + (Number.isFinite(cantidad) ? cantidad : (Array.isArray(x.jugadores) ? x.jugadores.length : 0));
    }, 0);

    return {
      temporada: {
        total: equiposTemporada.length,
        completas: equiposTemporada.filter(x => x.estado === "completo").length,
        pendientes: equiposTemporada.filter(x => x.estado === "pendiente").length,
        sinDatos: equiposTemporada.filter(x => String(x.estado || "").startsWith("sin_datos")).length,
        jugadores
      },
      fixtures: {
        total: registrosFixtures.length,
        alineaciones,
        bajas,
        rendimiento
      },
      backtest: {
        total: snapshots.length,
        cerrados: cerrados.length,
        conContexto: conContexto.length,
        cerradosConContexto: cerradosConContexto.length,
        pares,
        experimentales,
        invalidos,
        pendientesContexto
      },
      actualizado: {
        temporada: temporada.actualizado_en || null,
        fixtures: fixtures.actualizado_en || null,
        backtest: backtest.actualizado_resultados_en || null
      },
      ultimaEjecucion: {
        temporada: temporada.ultima_ejecucion || null,
        fixtures: fixtures.ultima_ejecucion || null
      }
    };
  }

  function formatoFecha(valor) {
    const n = fecha(valor);
    if (n === null) return "Sin registro";
    return new Intl.DateTimeFormat("es-CO", {
      dateStyle: "medium",
      timeStyle: "short",
      timeZone: "America/Bogota"
    }).format(new Date(n)) + " (Colombia)";
  }

  function poner(id, valor) {
    const nodo = document.getElementById(id);
    if (nodo) nodo.textContent = String(valor);
  }

  function barra(id, actual, total) {
    const nodo = document.getElementById(id);
    if (!nodo) return;
    const porcentaje = total > 0 ? Math.max(0, Math.min(100, actual / total * 100)) : 0;
    nodo.style.width = porcentaje.toFixed(1) + "%";
    nodo.setAttribute("aria-valuenow", porcentaje.toFixed(1));
  }

  function mostrarEstado(id, conteo) {
    poner(id + "Disponible", conteo.disponible);
    poner(id + "SinDatos", conteo.sin_datos);
    poner(id + "NoConsultado", conteo.no_consultado);
  }

  function renderizar(m) {
    poner("cjTemporadaTotal", m.temporada.total);
    poner("cjJugadores", m.temporada.jugadores.toLocaleString("es-CO"));
    poner("cjTemporadaCompleta", m.temporada.completas);
    poner("cjTemporadaPendiente", m.temporada.pendientes);
    poner("cjTemporadaSinDatos", m.temporada.sinDatos);

    poner("cjFixturesTotal", m.fixtures.total);
    mostrarEstado("cjAlineacion", m.fixtures.alineaciones);
    mostrarEstado("cjBajas", m.fixtures.bajas);
    mostrarEstado("cjRendimiento", m.fixtures.rendimiento);
    barra("cjBarAlineacion", m.fixtures.alineaciones.disponible, m.fixtures.total);
    barra("cjBarBajas", m.fixtures.bajas.disponible, m.fixtures.total);
    barra("cjBarRendimiento", m.fixtures.rendimiento.disponible, m.fixtures.total);

    poner("cjSnapshots", m.backtest.total);
    poner("cjConContexto", m.backtest.conContexto);
    poner("cjCerradosContexto", m.backtest.cerradosConContexto);
    poner("cjPares", m.backtest.pares);
    poner("cjCerrados", m.backtest.cerrados);
    poner("cjInvalidos", m.backtest.invalidos);
    poner("cjPendientes", m.backtest.pendientesContexto);
    poner("cjExperimentales", m.backtest.experimentales);
    barra("cjBarContexto", m.backtest.conContexto, m.backtest.total);

    poner("cjFechaTemporada", formatoFecha(m.actualizado.temporada));
    poner("cjFechaFixtures", formatoFecha(m.actualizado.fixtures));
    poner("cjFechaBacktest", formatoFecha(m.actualizado.backtest));

    const estado = document.getElementById("cjEstadoDatos");
    if (estado) {
      estado.textContent = "Datos cargados · Solo lectura";
      estado.className = "cj-status cj-status-ok";
    }
  }

  async function cargar() {
    const estado = document.getElementById("cjEstadoDatos");
    const boton = document.getElementById("cjActualizar");
    if (!estado) return;
    if (boton) boton.disabled = true;
    estado.textContent = "Consultando archivos públicos del proyecto...";
    estado.className = "cj-status";
    try {
      const sello = "v=" + Date.now();
      const respuestas = await Promise.all([
        fetch(URLS.temporada + "?" + sello, { cache: "no-store" }),
        fetch(URLS.fixtures + "?" + sello, { cache: "no-store" }),
        fetch(URLS.backtest + "?" + sello, { cache: "no-store" })
      ]);
      if (respuestas.some(r => !r.ok)) throw new Error("No fue posible leer uno o más archivos de datos.");
      const datos = await Promise.all(respuestas.map(r => r.json()));
      renderizar(calcularMetricas(datos[0], datos[1], datos[2]));
    } catch (error) {
      estado.textContent = "No se pudieron cargar los datos. Intenta actualizar nuevamente.";
      estado.className = "cj-status cj-status-error";
    } finally {
      if (boton) boton.disabled = false;
    }
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { calcularMetricas, contextoConDatos, contextosPrepartido };
  }

  if (root && root.document) {
    const iniciar = function () {
      const boton = root.document.getElementById("cjActualizar");
      if (boton) boton.addEventListener("click", cargar);
      if (root.document.getElementById("panelContextoJugadores")) cargar();
    };
    if (root.document.readyState === "loading") root.document.addEventListener("DOMContentLoaded", iniciar);
    else iniciar();
  }
})(typeof window !== "undefined" ? window : null);
