"""
Motor compartido (sin dependencia de Streamlit) para:
1. Detección de niveles horizontales pendientes y Mapa HeatMap 1D (Posible Entrada / Zona Activa).
2. Sello Fundamental de Salud del Negocio (4 Checks de John · 6D / DECA-PRO).
3. Calendario de próximo reporte de Earnings en sesiones hábiles NYSE y clima de ETFs sectoriales.
"""

from datetime import date
import math
from typing import Any, Callable, Dict, List, Optional, Tuple
import numpy as np
import pandas as pd


NOMBRES_EMPRESAS_SWING: Dict[str, str] = {
    "NVDA": "NVIDIA Corp.",
    "AAPL": "Apple Inc.",
    "INTC": "Intel Corp.",
    "MSFT": "Microsoft Corp.",
    "ORCL": "Oracle Corp.",
    "CRM": "Salesforce Inc.",
    "GOOGL": "Alphabet Inc.",
    "META": "Meta Platforms",
    "NFLX": "Netflix Inc.",
    "AMZN": "Amazon.com Inc.",
    "TSLA": "Tesla Inc.",
    "MCD": "McDonald's Corp.",
    "WMT": "Walmart Inc.",
    "PG": "Procter & Gamble",
    "KO": "Coca-Cola Co.",
    "JPM": "JPMorgan Chase",
    "BAC": "Bank of America",
    "V": "Visa Inc.",
    "UNH": "UnitedHealth Group",
    "LLY": "Eli Lilly & Co.",
    "JNJ": "Johnson & Johnson",
    "XOM": "Exxon Mobil Corp.",
    "CVX": "Chevron Corp.",
    "COP": "ConocoPhillips",
    "CAT": "Caterpillar Inc.",
    "GE": "GE Aerospace",
    "HON": "Honeywell Intl.",
    "FCX": "Freeport-McMoRan",
    "NEE": "NextEra Energy",
    "AMT": "American Tower",
    "SPY": "SPDR S&P 500 ETF",
}

MAPA_SECTOR_A_ETF: Dict[str, str] = {
    "Semiconductores y Hardware": "XLK",
    "Software y Nube": "XLK",
    "Comunicación Digital": "XLC",
    "Consumo Discrecional": "XLY",
    "Consumo Básico": "XLP",
    "Financiero": "XLF",
    "Salud": "XLV",
    "Energía": "XLE",
    "Industriales": "XLI",
    "Materiales e Infraestructura": "XLB",
}

ETFS_SECTORIALES_SPDR: List[str] = [
    "XLK",
    "XLC",
    "XLY",
    "XLP",
    "XLF",
    "XLV",
    "XLE",
    "XLI",
    "XLB",
]


def _agrupar_niveles_pivote(
    pivotes: List[Tuple[pd.Timestamp, float]],
    es_resistencia: bool,
    tol_pct: float,
    max_niveles: int,
) -> List[Dict[str, Any]]:
    """Fusiona pivotes cercanos (<= tol_pct) y conserva los más próximos al precio actual."""
    if not pivotes:
        return []
    ordenados = sorted(pivotes, key=lambda x: x[1], reverse=(not es_resistencia))
    grupos: List[Dict[str, Any]] = []
    for fecha, precio in ordenados:
        asignado = False
        for g in grupos:
            if abs(precio - g["precio"]) / max(0.01, g["precio"]) <= tol_pct:
                g["precio"] = max(g["precio"], precio) if es_resistencia else min(g["precio"], precio)
                if fecha < g["fecha"]:
                    g["fecha"] = fecha
                g["toques"] += 1
                asignado = True
                break
        if not asignado:
            grupos.append({"fecha": fecha, "precio": float(precio), "toques": 1})
    grupos.sort(key=lambda g: g["precio"], reverse=(not es_resistencia))
    return grupos[:max_niveles]


def calcular_niveles_horizontales_pendientes(
    df_1d: pd.DataFrame,
    precio_ref: Optional[float] = None,
    ventana: int = 5,
    max_por_lado: int = 3,
    tol_pct: float = 0.01,
) -> Dict[str, List[Dict[str, Any]]]:
    """
    Detecta niveles horizontales activos/pendientes sobre el historial completo:
    - Techos verdes (resistencias): máximos pivote aún no superados.
    - Pisos rojos (soportes): mínimos pivote aún no perforados.
    """
    vacio: Dict[str, List[Dict[str, Any]]] = {"resistencias": [], "soportes": []}
    if df_1d is None or df_1d.empty or len(df_1d) < (2 * ventana + 5):
        return vacio
    if not all(col in df_1d.columns for col in ("High", "Low", "Close")):
        return vacio

    highs = pd.to_numeric(df_1d["High"], errors="coerce").to_numpy(dtype=float)
    lows = pd.to_numeric(df_1d["Low"], errors="coerce").to_numpy(dtype=float)
    closes = pd.to_numeric(df_1d["Close"], errors="coerce").to_numpy(dtype=float)
    fechas = df_1d.index

    valid_c = closes[np.isfinite(closes)]
    if len(valid_c) == 0:
        return vacio
    ref = float(precio_ref) if (precio_ref and precio_ref > 0) else float(valid_c[-1])

    n = len(df_1d)
    res_raw: List[Tuple[pd.Timestamp, float]] = []
    sup_raw: List[Tuple[pd.Timestamp, float]] = []

    for i in range(ventana, n - ventana):
        hi = highs[i]
        lo = lows[i]
        if not (np.isfinite(hi) and np.isfinite(lo)):
            continue

        left_h = highs[i - ventana : i]
        right_h = highs[i + 1 : i + ventana + 1]
        if np.isfinite(left_h).all() and np.isfinite(right_h).all():
            if hi >= np.max(left_h) and hi > np.max(right_h):
                fut_h = highs[i + 1 :]
                if hi > ref and np.isfinite(fut_h).any() and np.nanmax(fut_h) <= hi:
                    res_raw.append((fechas[i], float(hi)))

        left_l = lows[i - ventana : i]
        right_l = lows[i + 1 : i + ventana + 1]
        if np.isfinite(left_l).all() and np.isfinite(right_l).all():
            if lo <= np.min(left_l) and lo < np.min(right_l):
                fut_l = lows[i + 1 :]
                if lo < ref and np.isfinite(fut_l).any() and np.nanmin(fut_l) >= lo:
                    sup_raw.append((fechas[i], float(lo)))

    resistencias = _agrupar_niveles_pivote(res_raw, es_resistencia=True, tol_pct=tol_pct, max_niveles=max_por_lado)
    soportes = _agrupar_niveles_pivote(sup_raw, es_resistencia=False, tol_pct=tol_pct, max_niveles=max_por_lado)
    return {"resistencias": resistencias, "soportes": soportes}


def calcular_plan_heatmap_1d(
    df_1d: pd.DataFrame,
    precio_ref: Optional[float] = None,
    prioridad: int = 7,
    stop_actual: Optional[float] = None,
    tol_cercania_pct: float = 2.5,
) -> Dict[str, Any]:
    """
    Combina pivotes pendientes (R1-R3 / S1-S3), medias EMA 8/21/50 y regresión (±1.5σ)
    para calcular Posible Entrada, Stop bajo zona, 1.ª Zona Verde y banderas de toque/cercanía.
    """
    vacio: Dict[str, Any] = {
        "disponible": False,
        "es_proyectado": False,
        "en_zona_ahora": False,
        "toco_zona_hoy": False,
        "cerca_zona_hoy": False,
        "etiqueta_modo": "SIN DATOS",
        "variante_modo": "neutral",
        "origen_zona": "Historial insuficiente",
        "entrada_plan": 0.0,
        "entrada_retesteo": 0.0,
        "zona_baja": 0.0,
        "zona_alta": 0.0,
        "dist_entrada_pct": 0.0,
        "stop_plan": 0.0,
        "dist_stop_plan_pct": 0.0,
        "riesgo_unit": 0.0,
        "tp1_plan_2r": 0.0,
        "tp2_plan_3r": 0.0,
        "zona_verde_r1": None,
        "objetivo_verde": 0.0,
        "origen_verde": "Banda +1.5σ",
        "recorrido_verde_r": 0.0,
        "techo_cercano_alerta": False,
        "piso_respaldo": None,
        "atr_14": 0.0,
        "low_hoy": 0.0,
        "cierre_hoy": 0.0,
        "niveles_sr": {"resistencias": [], "soportes": []},
    }
    if df_1d is None or df_1d.empty or len(df_1d) < 30:
        return vacio

    closes_s = pd.to_numeric(df_1d["Close"], errors="coerce").dropna()
    highs_s = pd.to_numeric(df_1d["High"], errors="coerce").reindex(closes_s.index)
    lows_s = pd.to_numeric(df_1d["Low"], errors="coerce").reindex(closes_s.index)
    if len(closes_s) < 30:
        return vacio

    cierre_1d = float(closes_s.iloc[-1])
    low_1d = float(lows_s.iloc[-1]) if pd.notna(lows_s.iloc[-1]) else cierre_1d
    px = float(precio_ref) if (precio_ref and precio_ref > 0) else cierre_1d

    ema8 = float(closes_s.ewm(span=8, adjust=False).mean().iloc[-1])
    ema21 = float(closes_s.ewm(span=21, adjust=False).mean().iloc[-1])
    ema50 = float(closes_s.ewm(span=50, adjust=False).mean().iloc[-1])
    prev_c = closes_s.shift(1)
    tr = pd.concat(
        [
            (highs_s - lows_s),
            (highs_s - prev_c).abs(),
            (lows_s - prev_c).abs(),
        ],
        axis=1,
    ).max(axis=1)
    atr_raw = float(tr.rolling(14, min_periods=1).mean().iloc[-1])
    atr = atr_raw if (np.isfinite(atr_raw) and atr_raw > 0) else (px * 0.02)
    swing_low_10 = float(lows_s.tail(10).min())
    swing_low_15 = float(lows_s.tail(15).min())

    win = closes_s.tail(100).to_numpy(dtype=float)
    if len(win) >= 20:
        x_arr = np.arange(len(win), dtype=float)
        dx = x_arr - x_arr.mean()
        denom = float((dx * dx).sum())
        pend = float(((win - win.mean()) * dx).sum() / denom) if denom > 0 else 0.0
        y_hat = win.mean() + pend * dx
        sd = float((win - y_hat).std(ddof=1)) if len(win) > 2 else (atr * 1.2)
        sd = sd if (np.isfinite(sd) and sd > 1e-6) else (atr * 1.2)
        z_val = float((win[-1] - y_hat[-1]) / sd)
        banda_roja = float(y_hat[-1] - 1.5 * sd)
        banda_verde = float(y_hat[-1] + 1.5 * sd)
    else:
        z_val = 0.0
        banda_roja = ema50 - 1.5 * atr
        banda_verde = ema50 + 1.5 * atr

    niveles_sr = calcular_niveles_horizontales_pendientes(df_1d, precio_ref=px)
    resistencias = niveles_sr.get("resistencias", [])
    soportes = niveles_sr.get("soportes", [])
    s1 = float(soportes[0]["precio"]) if soportes else None
    r1 = float(resistencias[0]["precio"]) if resistencias else None

    pri = int(prioridad)
    ent_retest = 0.0

    if pri <= 3:
        es_proyectado = False
        en_zona_ahora = True
        etiqueta_modo = "ZONA ACTIVA HOY"
        variante_modo = "pass"
        ent = round(cierre_1d, 2)

        candidatos_apoyo: List[float] = []
        if pri in (1, 2):
            for m_ref in (ema8, ema21):
                if ent - 1.6 * atr <= m_ref <= ent:
                    candidatos_apoyo.append(m_ref)
        if s1 and (ent - 1.6 * atr <= s1 <= ent):
            candidatos_apoyo.append(s1)
        if banda_roja > 0 and (ent - 1.6 * atr <= banda_roja <= ent):
            candidatos_apoyo.append(banda_roja)

        apoyo_base = min(candidatos_apoyo) if candidatos_apoyo else (ent - 0.55 * atr)
        z_baja = round(max(0.05, min(apoyo_base, ent - 0.30 * atr)), 2)
        z_alta = round(max(ent, px) + 0.12 * atr, 2)

        if stop_actual and 0 < stop_actual < ent:
            sl = round(float(stop_actual), 2)
        else:
            sl = round(max(0.05, min(swing_low_10 - 0.20 * atr, ent - atr)), 2)

        ent_retest_cand = round(0.50 * z_baja + 0.50 * ent, 2)
        ent_retest = ent_retest_cand if ent_retest_cand > (sl + 0.35 * atr) else ent

        if pri == 1:
            origen = "Doble confirmación 1D (Cruce EMAs + Giro en Zona Roja)"
        elif pri == 2:
            origen = "Ruptura confirmada al cierre sobre EMA 8 / 21 / 50"
        else:
            origen = "Rebote confirmado desde Zona Roja (-1.5σ)"

    elif pri in (5, 6):
        es_proyectado = True
        en_zona_ahora = False
        etiqueta_modo = "POSIBLE ENTRADA · PULLBACK"
        variante_modo = "info"
        ema_obj = ema21 if ema21 <= px - 0.35 * atr else min(ema21, ema50, px - 0.80 * atr)
        if s1 and (px * 0.84 <= s1 <= px * 0.992) and abs(s1 - ema_obj) <= 2.2 * atr:
            z_baja_raw = min(s1, ema_obj) - 0.15 * atr
            z_alta_raw = max(s1, ema_obj) + 0.15 * atr
            if (z_alta_raw - z_baja_raw) > 1.15 * atr:
                mid = 0.5 * (s1 + ema_obj)
                z_baja_raw, z_alta_raw = mid - 0.5 * atr, mid + 0.5 * atr
            z_baja = round(max(0.05, z_baja_raw), 2)
            z_alta = round(min(px * 0.995, max(z_baja + 0.05, z_alta_raw)), 2)
            ent = round(min(px * 0.992, 0.55 * z_alta + 0.45 * z_baja), 2)
            origen = "Confluencia EMA 21 + Piso histórico S1"
        else:
            ent = round(max(0.05, min(px * 0.99, ema_obj)), 2)
            z_baja = round(max(0.05, ent - 0.40 * atr), 2)
            z_alta = round(min(px * 0.995, ent + 0.25 * atr), 2)
            origen = "Descanso proyectado hacia EMA 21/50"

        sl_cand = min(z_baja - 0.65 * atr, ent - 1.10 * atr)
        if s1 and s1 < ent and (ent - s1) <= 2.2 * atr:
            sl_cand = min(sl_cand, s1 - 0.25 * atr)
        sl = round(max(0.05, sl_cand), 2)
        ent_retest = ent

    else:
        es_proyectado = True
        if z_val <= -1.35:
            en_zona_ahora = True
            etiqueta_modo = "EN ZONA ROJA · ESPERAR GIRO"
            variante_modo = "warn"
            piso_ref = s1 if (s1 and abs(px - s1) <= 1.5 * atr) else min(px, max(0.05, banda_roja))
            z_baja = round(max(0.05, min(piso_ref, px) - 0.25 * atr), 2)
            z_alta = round(max(z_baja + 0.05, max(piso_ref, px) + 0.15 * atr), 2)
            ent = round(cierre_1d, 2)
            sl = round(max(0.05, min(swing_low_10 - 0.20 * atr, z_baja - 0.55 * atr, ent - atr)), 2)
            origen = "Ya en Zona Roja (-1.5σ) · Falta vela diaria verde"
        else:
            en_zona_ahora = False
            etiqueta_modo = "POSIBLE ENTRADA · ZONA ROJA"
            variante_modo = "warn"
            s1_valido = s1 if (s1 and px * 0.80 <= s1 <= px * 0.992) else None
            br_valida = banda_roja if (0.05 < banda_roja <= px * 0.992) else None

            if s1_valido and br_valida and abs(s1_valido - br_valida) <= 1.8 * atr:
                z_baja_raw = min(s1_valido, br_valida) - 0.15 * atr
                z_alta_raw = max(s1_valido, br_valida) + 0.20 * atr
                if (z_alta_raw - z_baja_raw) > 1.2 * atr:
                    mid = 0.5 * (s1_valido + br_valida)
                    z_baja_raw, z_alta_raw = mid - 0.5 * atr, mid + 0.5 * atr
                z_baja = round(max(0.05, z_baja_raw), 2)
                z_alta = round(min(px * 0.995, max(z_baja + 0.05, z_alta_raw)), 2)
                ent = round(min(px * 0.992, 0.60 * z_alta + 0.40 * z_baja), 2)
                origen = "Confluencia Piso S1 + Banda -1.5σ"
            elif s1_valido and (not br_valida or s1_valido >= br_valida * 0.92):
                z_baja = round(max(0.05, s1_valido - 0.15 * atr), 2)
                z_alta = round(min(px * 0.995, max(z_baja + 0.05, s1_valido + 0.45 * atr)), 2)
                ent = round(min(px * 0.992, s1_valido + 0.20 * atr), 2)
                origen = "Piso histórico pendiente (S1)"
            elif br_valida:
                ent = round(max(0.05, min(px * 0.992, br_valida + 0.15 * atr)), 2)
                z_baja = round(max(0.05, br_valida - 0.35 * atr), 2)
                z_alta = round(min(px * 0.995, max(z_baja + 0.05, ent + 0.20 * atr)), 2)
                origen = "Banda estadística de descuento (-1.5σ)"
            else:
                ent = round(max(0.05, px - 1.35 * atr), 2)
                z_baja = round(max(0.05, ent - 0.40 * atr), 2)
                z_alta = round(min(px * 0.995, ent + 0.20 * atr), 2)
                origen = "Zona de soporte por volatilidad (ATR)"

            sl = round(max(0.05, min(z_baja - 0.65 * atr, ent - 1.05 * atr)), 2)
        ent_retest = ent

    if sl >= ent:
        sl = round(max(0.01, ent * 0.96), 2)

    zb_fin = min(z_baja, ent)
    za_fin = max(z_alta, ent)
    riesgo_u = round(max(0.05, ent - sl), 2)
    tp1_2r = round(ent + 2.0 * riesgo_u, 2)
    tp2_3r = round(ent + 3.0 * riesgo_u, 2)
    dist_ent_pct = round(((ent - px) / px) * 100.0, 2) if px > 0 else 0.0
    dist_sl_pct = round((riesgo_u / ent) * 100.0, 2) if ent > 0 else 0.0

    r1_sobre_ent: Optional[float] = None
    for niv_r in resistencias:
        if float(niv_r["precio"]) > ent + 0.25 * riesgo_u:
            r1_sobre_ent = round(float(niv_r["precio"]), 2)
            break
    if r1_sobre_ent is None and px > ent + 1.2 * riesgo_u:
        max_20d = float(highs_s.tail(20).max())
        if max_20d > ent + 0.5 * riesgo_u:
            r1_sobre_ent = round(max_20d, 2)

    if r1_sobre_ent is not None:
        obj_verde = r1_sobre_ent
        origen_verde = "Techo R1"
    elif banda_verde > ent + 0.6 * riesgo_u:
        obj_verde = round(banda_verde, 2)
        origen_verde = "Banda +1.5σ"
    else:
        obj_verde = round(ent + 2.5 * riesgo_u, 2)
        origen_verde = "Expansión +2.5R"

    rec_verde_r = round((obj_verde - ent) / riesgo_u, 2) if riesgo_u > 0 else 0.0
    techo_alerta = bool(r1 is not None and r1 > ent and ((r1 - ent) / riesgo_u) < 1.50)
    piso_respaldo = round(swing_low_15, 2) if (not soportes and swing_low_15 < px) else None

    respeta_stop = cierre_1d > sl
    toco_zona_hoy = bool(
        es_proyectado
        and respeta_stop
        and (en_zona_ahora or low_1d <= za_fin or cierre_1d <= za_fin)
    )
    cerca_zona_hoy = bool(
        es_proyectado
        and respeta_stop
        and (not toco_zona_hoy)
        and (-abs(tol_cercania_pct) <= dist_ent_pct <= 0.35)
    )

    return {
        "disponible": True,
        "es_proyectado": es_proyectado,
        "en_zona_ahora": en_zona_ahora,
        "toco_zona_hoy": toco_zona_hoy,
        "cerca_zona_hoy": cerca_zona_hoy,
        "etiqueta_modo": etiqueta_modo,
        "variante_modo": variante_modo,
        "origen_zona": origen,
        "entrada_plan": ent,
        "entrada_retesteo": ent_retest,
        "zona_baja": zb_fin,
        "zona_alta": za_fin,
        "dist_entrada_pct": dist_ent_pct,
        "stop_plan": sl,
        "dist_stop_plan_pct": dist_sl_pct,
        "riesgo_unit": riesgo_u,
        "tp1_plan_2r": tp1_2r,
        "tp2_plan_3r": tp2_3r,
        "zona_verde_r1": r1_sobre_ent,
        "objetivo_verde": obj_verde,
        "origen_verde": origen_verde,
        "recorrido_verde_r": rec_verde_r,
        "techo_cercano_alerta": techo_alerta,
        "piso_respaldo": piso_respaldo,
        "atr_14": round(atr, 2),
        "low_hoy": round(low_1d, 2),
        "cierre_hoy": round(cierre_1d, 2),
        "niveles_sr": niveles_sr,
    }


def formatear_usd_compacto(valor: Optional[float]) -> str:
    """Formatea cifras contables grandes en USD ($24.5B, $850M, -$1.2B)."""
    if valor is None or (isinstance(valor, float) and (math.isnan(valor) or math.isinf(valor))):
        return "N/D"
    v = float(valor)
    signo = "-" if v < 0 else ""
    abs_v = abs(v)
    if abs_v >= 1e12:
        return f"{signo}${abs_v / 1e12:.2f}T"
    if abs_v >= 1e9:
        return f"{signo}${abs_v / 1e9:.1f}B"
    if abs_v >= 1e6:
        return f"{signo}${abs_v / 1e6:.0f}M"
    return f"{signo}${abs_v:,.0f}"


def evaluar_salud_negocio_4d(ticker: str, precio_ref: float = 0.0) -> Dict[str, Any]:
    """
    Evalúa los 4 pilares fundamentales de John (6D / DECA-PRO):
    1. Ventas | 2. Rentabilidad y Caja | 3. Deuda y Solvencia | 4. Retorno al Accionista.
    """
    tk = str(ticker or "").strip().upper()
    vacio: Dict[str, Any] = {
        "disponible": False,
        "es_etf": False,
        "ticker": tk,
        "score": 0,
        "max_score": 4,
        "etiqueta": "SIN DATOS FUNDAMENTALES",
        "variante": "warn",
        "pilares": [],
        "resumen_corto": "Fundamentales por verificar",
        "resumen_portero": "No fue posible confirmar estados financieros en Yahoo Finance; verifica fundamentales manualmente.",
    }
    if not tk:
        return vacio

    if tk in {"SPY", "QQQ", "VOO"} | set(ETFS_SECTORIALES_SPDR):
        return {
            "disponible": True,
            "es_etf": True,
            "ticker": tk,
            "score": 4,
            "max_score": 4,
            "etiqueta": "ETF DIVERSIFICADO",
            "variante": "info",
            "pilares": [],
            "resumen_corto": "ETF diversificado",
            "resumen_portero": "Instrumento ETF diversificado: exento de auditoría contable individual.",
        }

    try:
        import yfinance as yf
        t_obj = yf.Ticker(tk)
        info = t_obj.info or {}
    except Exception:
        return vacio

    if not isinstance(info, dict) or not info:
        return vacio

    if str(info.get("quoteType") or "").upper() == "ETF":
        return {
            "disponible": True,
            "es_etf": True,
            "ticker": tk,
            "score": 4,
            "max_score": 4,
            "etiqueta": "ETF DIVERSIFICADO",
            "variante": "info",
            "pilares": [],
            "resumen_corto": "ETF diversificado",
            "resumen_portero": "Instrumento ETF diversificado: exento de auditoría contable individual.",
        }

    def _num(val: Any) -> Optional[float]:
        if val is None:
            return None
        try:
            f = float(val)
            return None if (math.isnan(f) or math.isinf(f)) else f
        except Exception:
            return None

    sector_yf = str(info.get("sector") or "").strip()
    es_financiero = "financial" in sector_yf.lower()
    es_infra_regulada = any(k in sector_yf.lower() for k in ("utilities", "real estate"))

    rev = _num(info.get("totalRevenue"))
    rev_g = _num(info.get("revenueGrowth"))
    ni = _num(info.get("netIncomeToCommon"))
    pm = _num(info.get("profitMargins"))
    om = _num(info.get("operatingMargins"))
    fcf = _num(info.get("freeCashflow"))
    ocf = _num(info.get("operatingCashflow"))
    cash = _num(info.get("totalCash"))
    debt = _num(info.get("totalDebt"))
    dte = _num(info.get("debtToEquity"))
    ebitda = _num(info.get("ebitda"))
    roe = _num(info.get("returnOnEquity"))
    roa = _num(info.get("returnOnAssets"))
    div_rate = _num(info.get("dividendRate"))
    trail_dy = _num(info.get("trailingAnnualDividendYield"))
    payout_raw = _num(info.get("payoutRatio"))
    eps_trail = _num(info.get("trailingEps"))
    px = (
        _num(info.get("currentPrice"))
        or _num(info.get("regularMarketPrice"))
        or _num(info.get("previousClose"))
        or (_num(precio_ref) if precio_ref > 0 else None)
    )

    if any(x is None for x in (rev, rev_g, ni)):
        try:
            fin = t_obj.financials
            if isinstance(fin, pd.DataFrame) and not fin.empty:
                c0 = fin.columns[0]
                for nom_r in ("Total Revenue", "Operating Revenue"):
                    if nom_r in fin.index and pd.notna(fin.loc[nom_r, c0]):
                        if rev is None:
                            rev = _num(fin.loc[nom_r, c0])
                        if rev_g is None and len(fin.columns) >= 2:
                            c1 = fin.columns[1]
                            r1_v = _num(fin.loc[nom_r, c1])
                            if r1_v and r1_v > 0 and rev is not None:
                                rev_g = (rev - r1_v) / r1_v
                        break
                if ni is None:
                    for nom_ni in ("Net Income", "Net Income Common Stockholders"):
                        if nom_ni in fin.index and pd.notna(fin.loc[nom_ni, c0]):
                            ni = _num(fin.loc[nom_ni, c0])
                            break
        except Exception:
            pass

    if pm is None and ni is not None and rev and rev > 0:
        pm = ni / rev

    if all(x is None for x in (rev, pm, debt, cash, roe)):
        return vacio

    pilares: List[Dict[str, Any]] = []
    puntos = 0
    alertas_cortas: List[str] = []

    rev_txt = formatear_usd_compacto(rev)
    if rev is not None and rev > 0:
        if rev_g is not None:
            rg_pct = rev_g * 100.0
            ok_ventas = rg_pct >= -2.0
            est_v = "CRECIENDO" if rg_pct >= 2.0 else ("ESTABLES" if ok_ventas else "CAYENDO")
            metrica_v = f"{rev_txt} ({rg_pct:+.1f}% YoY)"
            det_v = "Demanda comercial activa y estable." if ok_ventas else "Facturación contrayéndose año contra año."
        else:
            ok_ventas = True
            est_v = "POSITIVAS"
            metrica_v = f"{rev_txt} (YoY N/D)"
            det_v = "Facturación positiva confirmada."
    else:
        ok_ventas = False
        est_v = "DÉBIL / N/D"
        metrica_v = rev_txt
        det_v = "Sin ingresos operativos verificables."

    if ok_ventas:
        puntos += 1
    else:
        alertas_cortas.append("ventas en caída")
    pilares.append({"num": "01 · VENTAS", "cumple": ok_ventas, "estado": est_v, "metrica": metrica_v, "detalle": det_v})

    pm_pct = (pm * 100.0) if pm is not None else None
    om_pct = (om * 100.0) if om is not None else None
    flujo_ref = fcf if fcf is not None else ocf
    flujo_lbl = "FCF" if fcf is not None else ("OCF" if ocf is not None else "Caja")

    if es_financiero:
        roe_pct_f = (roe * 100.0) if roe is not None else 0.0
        ok_margen = bool((pm_pct is not None and pm_pct >= 10.0) or roe_pct_f >= 8.0)
        metrica_m = f"Margen {pm_pct:.1f}% · ROE {roe_pct_f:.1f}%" if pm_pct is not None else f"ROE {roe_pct_f:.1f}%"
    else:
        tiene_caja_pos = (flujo_ref is None) or (flujo_ref > 0)
        ok_margen = bool(pm_pct is not None and pm_pct >= 5.0 and tiene_caja_pos)
        flujo_txt = formatear_usd_compacto(flujo_ref) if flujo_ref is not None else "N/D"
        if pm_pct is not None:
            metrica_m = f"Neto {pm_pct:.1f}% · {flujo_lbl} {flujo_txt}"
        elif om_pct is not None:
            metrica_m = f"Oper. {om_pct:.1f}% · {flujo_lbl} {flujo_txt}"
        else:
            metrica_m = f"{flujo_lbl} {flujo_txt}"

    if ok_margen:
        puntos += 1
        est_m = "RENTABLE (>15%)" if (pm_pct is not None and pm_pct >= 15.0) else "POSITIVO"
        det_m = "Convierte ventas en beneficio real y flujo positivo."
    else:
        alertas_cortas.append("margen/caja débil")
        est_m = "COMPRIMIDO"
        det_m = "Margen estrecho o flujo de caja negativo tras gastos."
    pilares.append({"num": "02 · RENTABILIDAD", "cumple": ok_margen, "estado": est_m, "metrica": metrica_m, "detalle": det_m})

    if es_financiero:
        roa_pct = (roa * 100.0) if roa is not None else None
        ok_deuda = bool((roa_pct is not None and roa_pct >= 0.5) or (pm_pct is not None and pm_pct >= 12.0))
        est_d = "BANCA SÓLIDA" if ok_deuda else "REVISAR BALANCE"
        metrica_d = f"ROA {roa_pct:.2f}% · Liquidez {formatear_usd_compacto(cash)}" if roa_pct is not None else f"Liquidez {formatear_usd_compacto(cash)}"
        det_d = "Estructura bancaria evaluada por retorno sobre activos."
    else:
        tope_nd_ebitda = 6.0 if es_infra_regulada else 4.0
        tope_dte = 260.0 if es_infra_regulada else 180.0
        base_flujo_d = ebitda if (ebitda is not None and ebitda > 0) else (ocf if (ocf is not None and ocf > 0) else None)
        lbl_base_d = "EBITDA" if (ebitda is not None and ebitda > 0) else "OCF"

        if debt is not None and cash is not None:
            deuda_neta = debt - cash
            if deuda_neta <= 0:
                ok_deuda = True
                est_d = "CAJA NETA"
                metrica_d = f"Caja > Deuda ({formatear_usd_compacto(abs(deuda_neta))})"
                det_d = "Tiene más efectivo disponible que deuda financiera total."
            elif base_flujo_d is not None:
                ratio_nd = deuda_neta / base_flujo_d
                ok_deuda = ratio_nd <= tope_nd_ebitda
                est_d = "CONTROLADA" if ok_deuda else "ELEVADA"
                metrica_d = f"Deuda Neta {ratio_nd:.1f}x {lbl_base_d}"
                det_d = (
                    f"Deuda neta {formatear_usd_compacto(deuda_neta)} manejable con su flujo."
                    if ok_deuda
                    else f"Supera el umbral prudente ({tope_nd_ebitda:.1f}x {lbl_base_d})."
                )
            elif dte is not None:
                ok_deuda = dte <= tope_dte
                est_d = "MANEJABLE" if ok_deuda else "APALANCADA"
                metrica_d = f"Deuda/Patrim. {dte:.0f}%"
                det_d = "Apalancamiento dentro de rango operativo." if ok_deuda else "Apalancamiento contable exigente."
            else:
                ok_deuda = debt <= (rev * 0.8 if rev else debt)
                est_d = "MODERADA" if ok_deuda else "ALTA"
                metrica_d = f"Deuda {formatear_usd_compacto(debt)}"
                det_d = f"Efectivo en caja: {formatear_usd_compacto(cash)}."
        elif dte is not None:
            ok_deuda = dte <= tope_dte
            est_d = "MANEJABLE" if ok_deuda else "APALANCADA"
            metrica_d = f"Deuda/Patrim. {dte:.0f}%"
            det_d = "Evaluado sobre relación deuda/patrimonio."
        else:
            ok_deuda = True
            est_d = "SIN DEUDA / N/D"
            metrica_d = "Sin pasivo crítico"
            det_d = "No registra deuda financiera significativa."

    if ok_deuda:
        puntos += 1
    else:
        alertas_cortas.append("deuda exigente")
    pilares.append({"num": "03 · SOLVENCIA", "cumple": ok_deuda, "estado": est_d, "metrica": metrica_d, "detalle": det_d})

    dy_pct = 0.0
    if div_rate and div_rate > 0 and px and px > 0:
        dy_pct = (div_rate / px) * 100.0
    elif trail_dy and trail_dy > 0:
        dy_pct = trail_dy * 100.0 if trail_dy <= 1.0 else trail_dy

    payout_pct: Optional[float] = None
    if div_rate and div_rate > 0 and eps_trail is not None:
        payout_pct = 999.0 if eps_trail <= 0 else (div_rate / eps_trail) * 100.0
    elif payout_raw is not None and payout_raw > 0:
        payout_pct = payout_raw * 100.0 if payout_raw <= 3.0 else payout_raw

    roe_pct = (roe * 100.0) if roe is not None else None
    roa_pct_r = (roa * 100.0) if roa is not None else None
    tope_payout = 110.0 if es_infra_regulada else 85.0

    if dy_pct >= 0.15:
        if payout_pct is None:
            ok_ret = bool(ok_margen)
            est_r = "DIVIDENDO ACTIVO" if ok_ret else "REVISAR PAYOUT"
            metrica_r = f"Yield {dy_pct:.2f}%"
            det_r = "Distribuye efectivo periódico al accionista."
        elif 0.0 < payout_pct <= tope_payout:
            ok_ret = True
            est_r = "DIVIDENDO SANO"
            metrica_r = f"Yield {dy_pct:.2f}% · Payout {payout_pct:.0f}%"
            det_r = "Pago respaldado por ganancias sin ahogar el negocio."
        else:
            ok_ret = bool(flujo_ref is not None and flujo_ref > 0 and payout_pct <= 100.0)
            est_r = "CUBIERTO POR CAJA" if ok_ret else "PAYOUT EXIGIDO"
            p_lbl = ">100% (EPS≤0)" if payout_pct >= 500 else f"{payout_pct:.0f}%"
            metrica_r = f"Yield {dy_pct:.2f}% · Payout {p_lbl}"
            det_r = "Paga un porcentaje muy alto de sus beneficios actuales."
    else:
        alta_rent_cap = bool(
            (roe_pct is not None and roe_pct >= 12.0)
            or (roa_pct_r is not None and roa_pct_r >= 6.0)
            or (pm_pct is not None and pm_pct >= 12.0)
        )
        ok_ret = bool(alta_rent_cap and (flujo_ref is None or flujo_ref > 0))
        if ok_ret:
            est_r = "REINVERSIÓN ALTA"
            if roe_pct is not None and roe_pct > 0:
                metrica_r = f"Sin div. · ROE {roe_pct:.1f}%"
            elif pm_pct is not None:
                metrica_r = f"Sin div. · Margen {pm_pct:.1f}%"
            else:
                metrica_r = "Sin div. · Flujo positivo"
            det_r = "No reparte dividendo, pero compone capital con alta rentabilidad."
        else:
            est_r = "SIN RETORNO CLARO"
            metrica_r = f"Yield 0% · ROE {roe_pct:.1f}%" if roe_pct is not None else "Yield 0%"
            det_r = "No paga dividendo ni muestra alta rentabilidad sobre capital."

    if ok_ret:
        puntos += 1
    else:
        alertas_cortas.append("retorno/payout débil")
    pilares.append({"num": "04 · ACCIONISTA", "cumple": ok_ret, "estado": est_r, "metrica": metrica_r, "detalle": det_r})

    resumen_corto = f"{metrica_v} · {metrica_m} · {metrica_d} · {metrica_r}"
    if puntos >= 3:
        etiqueta = f"NEGOCIO SÓLIDO ({puntos}/4)"
        variante = "pass"
        resumen_p = f"Calidad fundamental aprobada ({puntos}/4 pilares: {resumen_corto})."
    elif puntos == 2:
        etiqueta = "SALUD MIXTA (2/4)"
        variante = "warn"
        resumen_p = f"Fundamentales mixtos (2/4 pilares; vigilar {', '.join(alertas_cortas)})."
    else:
        etiqueta = f"DETERIORO ({puntos}/4)"
        variante = "block"
        resumen_p = f"Posible trampa de valor ({puntos}/4 pilares; debilidad en {', '.join(alertas_cortas)})."

    return {
        "disponible": True,
        "es_etf": False,
        "ticker": tk,
        "score": puntos,
        "max_score": 4,
        "etiqueta": etiqueta,
        "variante": variante,
        "pilares": pilares,
        "resumen_corto": resumen_corto,
        "resumen_portero": resumen_p,
    }


def obtener_earnings_nyse(
    ticker: str,
    horizonte_dias: int = 20,
    fn_contar_sesiones: Optional[Callable[[date], Dict[str, int]]] = None,
    hoy_ny: Optional[date] = None,
) -> Dict[str, Any]:
    """Consulta la próxima fecha de Earnings en Yahoo Finance y mide sesiones hábiles NYSE."""
    vacio: Dict[str, Any] = {"disponible": False}
    tk = str(ticker or "").strip().upper()
    if not tk:
        return vacio

    try:
        import yfinance as yf
    except Exception:
        return vacio

    hoy_ref = hoy_ny or date.today()
    hoy_ts = pd.Timestamp(hoy_ref).normalize()
    candidatas: List[pd.Timestamp] = []

    def _norm(raw: Any) -> Optional[pd.Timestamp]:
        if raw is None:
            return None
        try:
            ts = pd.to_datetime(raw)
            if pd.isna(ts):
                return None
            if getattr(ts, "tzinfo", None) is not None:
                try:
                    ts = ts.tz_convert("America/New_York").tz_localize(None)
                except Exception:
                    ts = ts.tz_localize(None)
            return ts.normalize()
        except Exception:
            return None

    try:
        t_obj = yf.Ticker(tk)
    except Exception:
        return vacio

    try:
        cal = t_obj.calendar
        valores_raw: List[Any] = []
        if isinstance(cal, dict):
            ev = cal.get("Earnings Date")
            if isinstance(ev, (list, tuple, pd.Series, np.ndarray)):
                valores_raw.extend(list(ev))
            elif ev is not None:
                valores_raw.append(ev)
        elif isinstance(cal, pd.DataFrame) and not cal.empty:
            if "Earnings Date" in cal.index:
                valores_raw.extend(list(cal.loc["Earnings Date"].values.ravel()))
            elif "Earnings Date" in cal.columns:
                valores_raw.extend(list(cal["Earnings Date"].values.ravel()))
        for v in valores_raw:
            ts_ok = _norm(v)
            if ts_ok is not None and ts_ok >= hoy_ts:
                candidatas.append(ts_ok)
    except Exception:
        pass

    if not candidatas:
        try:
            ed = t_obj.get_earnings_dates(limit=6)
            if isinstance(ed, pd.DataFrame) and not ed.empty:
                for idx_d in ed.index:
                    ts_ok = _norm(idx_d)
                    if ts_ok is not None and ts_ok >= hoy_ts:
                        candidatas.append(ts_ok)
        except Exception:
            pass

    if not candidatas:
        return vacio

    fecha_ts = min(candidatas)
    fecha_d = fecha_ts.date()

    if fn_contar_sesiones is not None:
        conteo = fn_contar_sesiones(fecha_d)
        dias_cal = int(conteo["dias_calendario"])
        ses_hab = int(conteo["sesiones_habiles"])
    else:
        dias_cal = int((fecha_ts - hoy_ts).days)
        ses_hab = int(len(pd.bdate_range(start=hoy_ts + pd.Timedelta(days=1), end=fecha_ts))) if fecha_ts > hoy_ts else 0

    if dias_cal < 0:
        return vacio

    hor = max(1, int(horizonte_dias))
    return {
        "disponible": True,
        "fecha": fecha_ts.strftime("%Y-%m-%d"),
        "fecha_corta": fecha_ts.strftime("%d %b %Y"),
        "fecha_ts": fecha_ts,
        "dias_calendario": dias_cal,
        "sesiones_habiles": ses_hab,
        "alerta_inminente": ses_hab <= 5,
        "alerta_horizonte": ses_hab <= hor,
        "alerta_20d": ses_hab <= 20,
    }


def evaluar_clima_etfs_sectoriales(
    datos_etfs: Dict[str, pd.DataFrame],
    df_spy: Optional[pd.DataFrame],
) -> Dict[str, Dict[str, Any]]:
    """Calcula el clima de rotación (RS 20d vs SPY, Z-Score 100d y estado) de los 9 ETFs SPDR."""
    res: Dict[str, Dict[str, Any]] = {}
    ret_spy_20 = 0.0
    if df_spy is not None and not df_spy.empty and len(df_spy) >= 21:
        c_spy = pd.to_numeric(df_spy["Close"], errors="coerce").dropna()
        if len(c_spy) >= 21 and float(c_spy.iloc[-21]) > 0:
            ret_spy_20 = ((float(c_spy.iloc[-1]) / float(c_spy.iloc[-21])) - 1.0) * 100.0

    for etf in ETFS_SECTORIALES_SPDR:
        df_e = datos_etfs.get(etf)
        if df_e is None or df_e.empty or len(df_e) < 55:
            continue
        c = pd.to_numeric(df_e["Close"], errors="coerce").dropna()
        if len(c) < 55:
            continue

        px = float(c.iloc[-1])
        e21 = float(c.ewm(span=21, adjust=False).mean().iloc[-1])
        e50 = float(c.ewm(span=50, adjust=False).mean().iloc[-1])
        ret_20 = ((px / float(c.iloc[-21])) - 1.0) * 100.0 if len(c) >= 21 and float(c.iloc[-21]) > 0 else 0.0
        rs_20 = round(ret_20 - ret_spy_20, 2)

        win = c.tail(100).to_numpy(dtype=float)
        x_a = np.arange(len(win), dtype=float)
        dx = x_a - x_a.mean()
        pend = float(((win - win.mean()) * dx).sum() / max(1e-9, float((dx * dx).sum())))
        yh = win.mean() + pend * dx
        sd = max(1e-6, float((win - yh).std(ddof=1)))
        z_e = round(float((win[-1] - yh[-1]) / sd), 2)

        if px > e21 and px > e50 and rs_20 >= 0.0:
            clima, pri_c = "VIENTO A FAVOR", 1
        elif z_e <= -1.2:
            clima, pri_c = "ZONA DE GIRO", 2
        elif px < e21 and px < e50 and rs_20 <= -2.0:
            clima, pri_c = "PRESIÓN BAJISTA", 4
        else:
            clima, pri_c = "NEUTRO / MIXTO", 3

        res[etf] = {
            "etf": etf,
            "clima": clima,
            "prioridad_clima": pri_c,
            "rs_20d": rs_20,
            "z_score": z_e,
        }
    return res
