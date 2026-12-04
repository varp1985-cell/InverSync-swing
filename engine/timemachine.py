from typing import Any, Dict, List
import numpy as np
import pandas as pd
from engine.signals_1d import calcular_indicadores_1d


def _simular_operacion_historica(
    df_ind: pd.DataFrame,
    idx_entrada: int,
    horizonte_dias: int = 20,
    ratio_objetivo: float = 3.0,
) -> Dict[str, Any]:
    """Evalúa hacia adelante una señal histórica real usando regla conservadora (Stop primero)."""
    fila = df_ind.iloc[idx_entrada]
    entry = float(fila["Close"])
    atr = float(fila["ATR_14"]) if pd.notna(fila["ATR_14"]) else entry * 0.02
    swing_low = float(fila["SWING_LOW_10"]) if pd.notna(fila["SWING_LOW_10"]) else entry - atr

    stop = max(0.01, min(swing_low - (0.20 * atr), entry - atr))
    riesgo = entry - stop
    if riesgo <= 0.01:
        stop = max(0.01, entry - atr)
        riesgo = max(0.01, entry - stop)

    tp = entry + (ratio_objetivo * riesgo)
    ultimo_idx = min(len(df_ind) - 1, idx_entrada + horizonte_dias)

    for j in range(idx_entrada + 1, ultimo_idx + 1):
        vela = df_ind.iloc[j]
        o_p = float(vela["Open"])
        h_p = float(vela["High"])
        l_p = float(vela["Low"])

        # Gaps de apertura tienen prioridad real de ejecución
        if o_p <= stop:
            return {"resultado": -1, "r": (o_p - entry) / riesgo, "idx_salida": j}
        if o_p >= tp:
            return {"resultado": 1, "r": (o_p - entry) / riesgo, "idx_salida": j}

        # Regla conservadora: si en la misma vela toca Stop y TP, se asume Stop primero
        if l_p <= stop:
            return {"resultado": -1, "r": -1.0, "idx_salida": j}
        if h_p >= tp:
            return {"resultado": 1, "r": ratio_objetivo, "idx_salida": j}

    cierre_final = float(df_ind.iloc[ultimo_idx]["Close"])
    return {
        "resultado": 0,
        "r": (cierre_final - entry) / riesgo,
        "idx_salida": ultimo_idx,
    }


def ejecutar_backtest_historico(
    df_1d: pd.DataFrame,
    modo_senial: str = "AMBOS",
    horizonte_dias: int = 20,
    ratio_objetivo: float = 3.0,
) -> Dict[str, Any]:
    """Recorre los últimos 2 años de velas 1D y audita cada vez que saltó la misma señal."""
    df_ind = calcular_indicadores_1d(df_1d)
    if len(df_ind) < 60:
        return {
            "total": 0,
            "objetivo": 0,
            "stop": 0,
            "sin_resolver": 0,
            "win_rate_resueltas_pct": 0.0,
            "esperanza_r": 0.0,
        }

    modo = modo_senial.upper()
    if modo == "EMA":
        mascara = df_ind["SIG_EMA_CRUCE"].fillna(False).to_numpy()
    elif modo == "ZONA_ROJA":
        mascara = df_ind["SIG_ZONA_ROJA_GIRO"].fillna(False).to_numpy()
    else:
        mascara = (
            df_ind["SIG_EMA_CRUCE"].fillna(False) | df_ind["SIG_ZONA_ROJA_GIRO"].fillna(False)
        ).to_numpy()

    resultados: List[Dict[str, Any]] = []
    bloqueado_hasta = -1
    limite_i = len(df_ind) - 5  # Exige al menos 5 sesiones posteriores para evaluar

    for i in range(55, limite_i):
        if i <= bloqueado_hasta:
            continue
        if mascara[i]:
            res = _simular_operacion_historica(
                df_ind=df_ind,
                idx_entrada=i,
                horizonte_dias=horizonte_dias,
                ratio_objetivo=ratio_objetivo,
            )
            resultados.append(res)
            bloqueado_hasta = int(res["idx_salida"])

    if not resultados:
        return {
            "total": 0,
            "objetivo": 0,
            "stop": 0,
            "sin_resolver": 0,
            "win_rate_resueltas_pct": 0.0,
            "esperanza_r": 0.0,
        }

    total = len(resultados)
    hits_tp = sum(1 for r in resultados if r["resultado"] == 1)
    hits_sl = sum(1 for r in resultados if r["resultado"] == -1)
    sin_res = sum(1 for r in resultados if r["resultado"] == 0)
    resueltas = hits_tp + hits_sl
    win_rate = (hits_tp / resueltas) * 100.0 if resueltas > 0 else 0.0
    esp_r = float(np.mean([r["r"] for r in resultados]))

    return {
        "total": total,
        "objetivo": hits_tp,
        "stop": hits_sl,
        "sin_resolver": sin_res,
        "win_rate_resueltas_pct": round(win_rate, 1),
        "esperanza_r": round(esp_r, 3),
    }


def ejecutar_time_machine_1d(
    df_1d: pd.DataFrame,
    entry_price: float,
    stop_price: float,
    tp_price: float,
    modo_senial: str = "AMBOS",
    horizonte_dias: int = 20,
    n_sims: int = 10000,
    ventana_muestreo: int = 252,
    seed: int = 42,
) -> Dict[str, Any]:
    """
    Ejecuta 10,000 simulaciones Monte Carlo remuestreando velas OHLC reales del propio activo
    e integra el backtest histórico de la misma señal en 1D.
    """
    if entry_price <= stop_price:
        raise ValueError("El precio de entrada debe ser estrictamente mayor que el Stop Loss.")
    if tp_price <= entry_price:
        raise ValueError("El Take Profit debe ser estrictamente mayor que el precio de entrada.")

    riesgo_accion = entry_price - stop_price
    ratio_r = (tp_price - entry_price) / riesgo_accion

    # Construir muestra empírica OHLC respecto al cierre previo (conserva gaps y mechas reales)
    muestra = df_1d.tail(ventana_muestreo + 1).copy()
    prev_c = muestra["Close"].shift(1)
    valido = prev_c.notna() & (prev_c > 0)

    ret_o = (muestra.loc[valido, "Open"] / prev_c.loc[valido]).to_numpy(dtype=float)
    ret_h = (muestra.loc[valido, "High"] / prev_c.loc[valido]).to_numpy(dtype=float)
    ret_l = (muestra.loc[valido, "Low"] / prev_c.loc[valido]).to_numpy(dtype=float)
    ret_c = (muestra.loc[valido, "Close"] / prev_c.loc[valido]).to_numpy(dtype=float)

    n_muestra = len(ret_c)
    if n_muestra < 40:
        raise ValueError("Historial insuficiente para correr las 10,000 simulaciones.")

    rng = np.random.default_rng(seed)
    indices = rng.integers(0, n_muestra, size=(n_sims, horizonte_dias))

    activo = np.ones(n_sims, dtype=bool)
    precio_actual = np.full(n_sims, entry_price, dtype=float)
    resultado = np.zeros(n_sims, dtype=np.int8)  # 1: TP, -1: Stop, 0: Abierto
    ret_r = np.zeros(n_sims, dtype=float)

    # Guardar trayectorias para graficar abanico de percentiles (P10, P50, P90)
    trayectorias = np.empty((n_sims, horizonte_dias + 1), dtype=float)
    trayectorias[:, 0] = entry_price

    for dia in range(horizonte_dias):
        idx_d = indices[:, dia]
        p_open = precio_actual * ret_o[idx_d]
        p_high = precio_actual * ret_h[idx_d]
        p_low = precio_actual * ret_l[idx_d]
        p_close = precio_actual * ret_c[idx_d]

        # 1. Gap bajista por debajo del Stop
        gap_sl = activo & (p_open <= stop_price)
        if np.any(gap_sl):
            resultado[gap_sl] = -1
            ret_r[gap_sl] = (p_open[gap_sl] - entry_price) / riesgo_accion
            precio_actual[gap_sl] = p_open[gap_sl]
            activo[gap_sl] = False

        # 2. Gap alcista por encima del Take Profit
        gap_tp = activo & (p_open >= tp_price)
        if np.any(gap_tp):
            resultado[gap_tp] = 1
            ret_r[gap_tp] = (p_open[gap_tp] - entry_price) / riesgo_accion
            precio_actual[gap_tp] = p_open[gap_tp]
            activo[gap_tp] = False

        # 3. Stop tocado durante la sesión (prioridad conservadora ante toque doble)
        hit_sl = activo & (p_low <= stop_price)
        if np.any(hit_sl):
            resultado[hit_sl] = -1
            ret_r[hit_sl] = -1.0
            precio_actual[hit_sl] = stop_price
            activo[hit_sl] = False

        # 4. Take Profit tocado durante la sesión
        hit_tp = activo & (p_high >= tp_price)
        if np.any(hit_tp):
            resultado[hit_tp] = 1
            ret_r[hit_tp] = ratio_r
            precio_actual[hit_tp] = tp_price
            activo[hit_tp] = False

        # Actualizar cierres de las simulaciones que siguen vivas
        if np.any(activo):
            precio_actual[activo] = p_close[activo]

        trayectorias[:, dia + 1] = precio_actual

    # Valorar en múltiplos R las simulaciones que siguen abiertas al vencer el horizonte
    if np.any(activo):
        ret_r[activo] = (precio_actual[activo] - entry_price) / riesgo_accion

    pct_objetivo = float(np.mean(resultado == 1) * 100.0)
    pct_stop = float(np.mean(resultado == -1) * 100.0)
    pct_abierto = float(np.mean(resultado == 0) * 100.0)
    esperanza_r = float(np.mean(ret_r))
    resueltas_mask = resultado != 0
    win_rate_res = (
        float(np.mean(resultado[resueltas_mask] == 1) * 100.0) if np.any(resueltas_mask) else 0.0
    )

    p10 = np.percentile(trayectorias, 10, axis=0).round(2).tolist()
    p50 = np.percentile(trayectorias, 50, axis=0).round(2).tolist()
    p90 = np.percentile(trayectorias, 90, axis=0).round(2).tolist()

    # Correr en paralelo el backtest histórico real de los últimos 2 años
    backtest = ejecutar_backtest_historico(
        df_1d=df_1d,
        modo_senial=modo_senial,
        horizonte_dias=horizonte_dias,
        ratio_objetivo=ratio_r,
    )

    # Veredicto estadístico claro (con ratio 1:3 el punto de equilibrio resuelto es ~25%)
    if esperanza_r >= 0.15 and pct_objetivo >= 25.0:
        veredicto = "🟢 VENTAJA FAVORABLE"
    elif esperanza_r > 0.0:
        veredicto = "🟡 VENTAJA MARGINAL (CAUTELA)"
    else:
        veredicto = "🔴 SIN VENTAJA ESTADÍSTICA"

    return {
        "n_sims": n_sims,
        "horizonte_dias": horizonte_dias,
        "ratio_r": round(ratio_r, 2),
        "dias_muestra": n_muestra,
        "pct_objetivo": round(pct_objetivo, 1),
        "pct_stop": round(pct_stop, 1),
        "pct_abierto": round(pct_abierto, 1),
        "win_rate_resueltas_pct": round(win_rate_res, 1),
        "esperanza_r": round(esperanza_r, 3),
        "veredicto": veredicto,
        "curvas": {
            "dias": list(range(horizonte_dias + 1)),
            "p10": p10,
            "p50": p50,
            "p90": p90,
        },
        "backtest_real": backtest,
    }
