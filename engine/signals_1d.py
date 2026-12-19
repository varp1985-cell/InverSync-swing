from typing import Any, Dict, List
import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view


def _calcular_rsi(close: pd.Series, periodo: int = 14) -> pd.Series:
    """Calcula el RSI con suavizado de Wilder."""
    delta = close.diff()
    ganancia = delta.clip(lower=0.0)
    perdida = (-delta).clip(lower=0.0)

    avg_gain = ganancia.ewm(alpha=1.0 / periodo, min_periods=periodo, adjust=False).mean()
    avg_loss = perdida.ewm(alpha=1.0 / periodo, min_periods=periodo, adjust=False).mean()

    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    rsi_vals = np.where(
        avg_loss == 0,
        np.where(avg_gain == 0, 50.0, 100.0),
        100.0 - (100.0 / (1.0 + rs)),
    )
    rsi = pd.Series(rsi_vals, index=close.index, dtype=float)
    return rsi.where(avg_gain.notna(), np.nan)


def _calcular_atr(df: pd.DataFrame, periodo: int = 14) -> pd.Series:
    """Calcula el Average True Range (ATR) diario."""
    high = df["High"]
    low = df["Low"]
    prev_close = df["Close"].shift(1)

    tr = pd.concat(
        [
            high - low,
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1.0 / periodo, min_periods=periodo, adjust=False).mean()


def _calcular_canal_regresion(
    close: pd.Series,
    ventana: int = 100,
    banda_std: float = 1.5,
) -> pd.DataFrame:
    """Calcula canal de regresión lineal móvil (Zona Roja y Zona Verde) y Z-Score."""
    n = len(close)
    w = min(ventana, n)
    mid_arr = np.full(n, np.nan, dtype=float)
    roja_arr = np.full(n, np.nan, dtype=float)
    verde_arr = np.full(n, np.nan, dtype=float)
    z_arr = np.full(n, np.nan, dtype=float)

    if w >= 20:
        vals = close.to_numpy(dtype=float)
        ventanas = sliding_window_view(vals, window_shape=w)

        x = np.arange(w, dtype=float)
        x_mean = x.mean()
        dx = x - x_mean
        sxx = float((dx * dx).sum())

        y_mean = ventanas.mean(axis=1, keepdims=True)
        slope = ((ventanas - y_mean) * dx).sum(axis=1) / sxx
        intercept = y_mean[:, 0] - slope * x_mean

        y_hat = intercept[:, None] + slope[:, None] * x[None, :]
        residuos = ventanas - y_hat
        std = residuos.std(axis=1, ddof=1)
        mid = y_hat[:, -1]

        mid_arr[w - 1 :] = mid
        roja_arr[w - 1 :] = mid - banda_std * std
        verde_arr[w - 1 :] = mid + banda_std * std
        z_arr[w - 1 :] = np.where(std > 1e-9, (ventanas[:, -1] - mid) / std, np.nan)

    return pd.DataFrame(
        {
            "REG_MID": mid_arr,
            "REG_ZONA_ROJA": roja_arr,
            "REG_ZONA_VERDE": verde_arr,
            "Z_SCORE": z_arr,
        },
        index=close.index,
    )


def calcular_indicadores_1d(df_1d: pd.DataFrame) -> pd.DataFrame:
    """Añade EMA 8/21/50, RSI 14, ATR 14, Canal de Regresión y banderas de gatillo 1D."""
    df = df_1d.copy()
    close = df["Close"]

    df["EMA_8"] = close.ewm(span=8, adjust=False).mean()
    df["EMA_21"] = close.ewm(span=21, adjust=False).mean()
    df["EMA_50"] = close.ewm(span=50, adjust=False).mean()
    df["RSI_14"] = _calcular_rsi(close, periodo=14)
    df["ATR_14"] = _calcular_atr(df, periodo=14)
    df["SWING_LOW_10"] = df["Low"].rolling(window=10, min_periods=5).min()

    canal = _calcular_canal_regresion(close, ventana=100, banda_std=1.5)
    for col in canal.columns:
        df[col] = canal[col]

    # Señales históricas vectorizadas (reutilizadas en el Radar y en la Time Machine)
    sobre_3 = (close > df["EMA_8"]) & (close > df["EMA_21"]) & (close > df["EMA_50"])
    df["SOBRE_3_EMAS"] = sobre_3
    df["SIG_EMA_CRUCE"] = sobre_3 & (~sobre_3.shift(1, fill_value=False))

    vela_alcista = df["Close"] > df["Open"]
    rsi_girando = df["RSI_14"] > df["RSI_14"].shift(1)
    en_zona_roja = df["Z_SCORE"] <= -1.5
    df["SIG_ZONA_ROJA_GIRO"] = en_zona_roja & (vela_alcista | rsi_girando)

    return df


def evaluar_regimen_mercado(df_spy: pd.DataFrame) -> Dict[str, Any]:
    """Evalúa el clima general del S&P 500 (SPY) en velas diarias 1D."""
    if df_spy is None or len(df_spy) < 55:
        return {
            "disponible": False,
            "estado": "SIN DATOS SPY",
            "variante": "neutral",
            "color": "#8B949E",
            "cierre": 0.0,
            "var_1d_pct": 0.0,
            "rsi_14": 50.0,
            "detalle": "Sincroniza el escáner para evaluar la tendencia del S&P 500.",
        }

    df_ind = calcular_indicadores_1d(df_spy)
    hoy = df_ind.iloc[-1]
    ayer = df_ind.iloc[-2]
    cierre = float(hoy["Close"])
    cierre_prev = float(ayer["Close"])
    var_pct = ((cierre - cierre_prev) / cierre_prev) * 100.0 if cierre_prev > 0 else 0.0
    ema21 = float(hoy["EMA_21"])
    ema50 = float(hoy["EMA_50"])
    rsi = float(hoy["RSI_14"]) if pd.notna(hoy["RSI_14"]) else 50.0

    if cierre > ema21 and cierre > ema50:
        return {
            "disponible": True,
            "estado": "VIENTO A FAVOR",
            "variante": "pass",
            "color": "#34D399",
            "cierre": round(cierre, 2),
            "var_1d_pct": round(var_pct, 2),
            "rsi_14": round(rsi, 1),
            "detalle": f"SPY sobre EMA 21 (${ema21:,.2f}) y EMA 50 (${ema50:,.2f}) · Entorno favorable para compras.",
        }
    if cierre >= ema50 or cierre >= ema21:
        return {
            "disponible": True,
            "estado": "RÉGIMEN MIXTO",
            "variante": "warn",
            "color": "#FBBF24",
            "cierre": round(cierre, 2),
            "var_1d_pct": round(var_pct, 2),
            "rsi_14": round(rsi, 1),
            "detalle": f"SPY entre EMA 21 (${ema21:,.2f}) y EMA 50 (${ema50:,.2f}) · Priorizar señales con alta ventaja.",
        }
    return {
        "disponible": True,
        "estado": "PRESIÓN BAJISTA",
        "variante": "block",
        "color": "#F87171",
        "cierre": round(cierre, 2),
        "var_1d_pct": round(var_pct, 2),
        "rsi_14": round(rsi, 1),
        "detalle": f"SPY debajo de EMA 21 (${ema21:,.2f}) y EMA 50 (${ema50:,.2f}) · Riesgo alto de barrido de Stops.",
    }


def evaluar_activo_1d(
    ticker: str,
    df_1d: pd.DataFrame,
    sector: str = "Sin Sector",
) -> Dict[str, Any]:
    """Evalúa la última vela diaria cerrada y calcula Entrada, Stop Loss, TP1 (2R), TP2 (3R) y lectura táctica."""
    df_ind = calcular_indicadores_1d(df_1d)
    if len(df_ind) < 55:
        raise ValueError(f"{ticker}: historial insuficiente para cálculo 1D.")

    hoy = df_ind.iloc[-1]
    ayer = df_ind.iloc[-2]

    cierre = float(hoy["Close"])
    cierre_prev = float(ayer["Close"])
    cambio_pct = ((cierre - cierre_prev) / cierre_prev) * 100.0 if cierre_prev > 0 else 0.0

    ema8 = float(hoy["EMA_8"])
    ema21 = float(hoy["EMA_21"])
    ema50 = float(hoy["EMA_50"])
    rsi = float(hoy["RSI_14"]) if pd.notna(hoy["RSI_14"]) else 50.0
    atr = float(hoy["ATR_14"]) if pd.notna(hoy["ATR_14"]) else round(cierre * 0.02, 2)
    z_score = float(hoy["Z_SCORE"]) if pd.notna(hoy["Z_SCORE"]) else 0.0
    zona_roja = float(hoy["REG_ZONA_ROJA"]) if pd.notna(hoy["REG_ZONA_ROJA"]) else np.nan
    zona_verde = float(hoy["REG_ZONA_VERDE"]) if pd.notna(hoy["REG_ZONA_VERDE"]) else np.nan

    # Modo A: Tendencia (EMA 8, 21 y 50)
    gatillo_ema = bool(hoy["SIG_EMA_CRUCE"])
    sobre_3_emas = bool(hoy["SOBRE_3_EMAS"])
    ema_max = max(ema8, ema21, ema50)
    dist_ema_pct = ((cierre - ema_max) / ema_max) * 100.0

    if gatillo_ema:
        modo_a = "🟢 CRUCE 3 EMAs"
    elif sobre_3_emas:
        modo_a = "🔵 Sobre 3 EMAs"
    elif dist_ema_pct >= -2.0:
        modo_a = "⏳ Cerca de 3 EMAs"
    else:
        modo_a = "⚪ Bajo EMAs"

    # Modo B: Fin de Ciclo (Canal de Regresión Z-Score)
    gatillo_roja = bool(hoy["SIG_ZONA_ROJA_GIRO"])
    if gatillo_roja:
        modo_b = "🟢 ZONA ROJA + GIRO"
    elif z_score <= -1.5:
        modo_b = "⏳ Zona Roja (Sin giro)"
    elif z_score >= 1.5:
        modo_b = "🎯 Zona Verde (Objetivo)"
    else:
        modo_b = "⚪ Zona Neutra"

    # Veredicto consolidado, prioridad y explicación en lenguaje claro
    if gatillo_ema and gatillo_roja:
        estado, prioridad = "🟢 GATILLO DOBLE", 1
        lectura = f"Confluencia alcista: cruce de 3 EMAs + rebote estadístico ({z_score:+.2f}σ)"
    elif gatillo_ema:
        estado, prioridad = "🟢 GATILLO EMA 1D", 2
        lectura = f"Ruptura al cierre sobre EMA 8/21/50 (RSI {rsi:.0f}) · Evaluar entrada"
    elif gatillo_roja:
        estado, prioridad = "🟢 GATILLO FIN CICLO", 3
        lectura = f"Giro alcista en piso estadístico ({z_score:+.2f}σ, RSI {rsi:.0f}) · Evaluar rebote"
    elif (z_score <= -1.5) or (not sobre_3_emas and dist_ema_pct >= -2.0):
        estado, prioridad = "⏳ EN PREPARACIÓN", 4
        if z_score <= -1.5:
            lectura = f"En zona de descuento ({z_score:+.2f}σ) aún sin giro · Esperar vela alcista"
        else:
            lectura = f"A {dist_ema_pct:+.1f}% de superar las 3 EMAs · Vigilar próximo cierre"
    elif z_score >= 1.5:
        estado, prioridad = "🎯 ZONA VERDE", 5
        lectura = f"Extendido en techo del canal ({z_score:+.2f}σ) · Evitar compras por sobreprecio"
    elif sobre_3_emas:
        estado, prioridad = "🔵 EN TENDENCIA", 6
        lectura = f"Tendencia activa sobre 3 EMAs (RSI {rsi:.0f}) · Esperar retroceso para entrar"
    else:
        estado, prioridad = "⚪ EN BANQUILLO", 7
        lectura = f"Bajo medias móviles ({dist_ema_pct:+.1f}% a EMAs) · Sin señal activa hoy"

    # Plan de salida: Stop bajo mínimo de 10d (mínimo 1 ATR), TP1 en +2.0R (Alpaca) y TP2 en +3.0R (Referencia)
    swing_low = float(hoy["SWING_LOW_10"]) if pd.notna(hoy["SWING_LOW_10"]) else cierre - atr
    stop_tecnico = swing_low - (0.20 * atr)
    stop_sugerido = round(max(0.01, min(stop_tecnico, cierre - atr)), 2)

    riesgo_accion = round(cierre - stop_sugerido, 2)
    if riesgo_accion <= 0:
        stop_sugerido = round(max(0.01, cierre - atr), 2)
        riesgo_accion = round(cierre - stop_sugerido, 2)

    riesgo_dist_pct = round((riesgo_accion / cierre) * 100.0, 2)
    tp1_2r = round(cierre + (2.0 * riesgo_accion), 2)
    tp2_3r = round(cierre + (3.0 * riesgo_accion), 2)

    return {
        "Ticker": ticker,
        "Sector": sector,
        "Estado": estado,
        "Prioridad": prioridad,
        "Lectura Táctica": lectura,
        "Cierre ($)": round(cierre, 2),
        "Var 1D (%)": round(cambio_pct, 2),
        "Modo A (EMAs)": modo_a,
        "Modo B (Regresión)": modo_b,
        "RSI 14": round(rsi, 1),
        "Z-Score": round(z_score, 2),
        "ATR 14 ($)": round(atr, 2),
        "Stop Sugerido ($)": stop_sugerido,
        "Dist. Stop (%)": riesgo_dist_pct,
        "TP1 2R ($)": tp1_2r,
        "TP2 3R ($)": tp2_3r,
        "Objetivo 1:3 ($)": tp2_3r,
        "Zona Roja ($)": round(zona_roja, 2) if pd.notna(zona_roja) else None,
        "Zona Verde ($)": round(zona_verde, 2) if pd.notna(zona_verde) else None,
        "Fecha Vela": df_ind.index[-1].strftime("%Y-%m-%d"),
    }


def escanear_swingfolio(
    datos_1d: Dict[str, pd.DataFrame],
    mapa_sectores: Dict[str, str],
) -> pd.DataFrame:
    """Escanea todos los activos descargados y devuelve la tabla ordenada por prioridad."""
    filas: List[Dict[str, Any]] = []
    for ticker, df_1d in datos_1d.items():
        try:
            fila = evaluar_activo_1d(
                ticker=ticker,
                df_1d=df_1d,
                sector=mapa_sectores.get(ticker, "Sin Sector"),
            )
            filas.append(fila)
        except Exception:
            continue

    if not filas:
        return pd.DataFrame()

    df_res = pd.DataFrame(filas)
    return df_res.sort_values(
        by=["Prioridad", "Z-Score", "Ticker"],
        ascending=[True, True, True],
    ).reset_index(drop=True)
