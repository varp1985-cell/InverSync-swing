import math
from typing import Any, Dict, List, Optional
import pandas as pd


def detectar_gap_ultima_vela(df_1d: Optional[pd.DataFrame]) -> Dict[str, Any]:
    """Mide el hueco de apertura (gap) y la variación diaria de la última vela 1D."""
    if df_1d is None or len(df_1d) < 2:
        return {"gap_pct": 0.0, "var_1d_pct": 0.0, "alerta_gap": False}

    hoy = df_1d.iloc[-1]
    ayer = df_1d.iloc[-2]
    cierre_prev = float(ayer["Close"])
    if cierre_prev <= 0:
        return {"gap_pct": 0.0, "var_1d_pct": 0.0, "alerta_gap": False}

    gap_pct = ((float(hoy["Open"]) - cierre_prev) / cierre_prev) * 100.0
    var_1d_pct = ((float(hoy["Close"]) - cierre_prev) / cierre_prev) * 100.0
    alerta_gap = (gap_pct <= -2.5) or (var_1d_pct <= -3.5)

    return {
        "gap_pct": round(gap_pct, 2),
        "var_1d_pct": round(var_1d_pct, 2),
        "alerta_gap": alerta_gap,
    }


def evaluar_orden_swing(
    ticker: str,
    sector: str,
    entry_price: float,
    stop_price: float,
    tp_price: float,
    cuenta: Dict[str, Any],
    posiciones_abiertas: List[Dict[str, Any]],
    ordenes_abiertas: List[Dict[str, Any]],
    mapa_sectores: Dict[str, str],
    riesgo_pct: float = 0.30,
    tm_resultado: Optional[Dict[str, Any]] = None,
    df_1d: Optional[pd.DataFrame] = None,
    mercado_abierto: bool = True,
    max_posiciones: int = 6,
    max_por_sector: int = 2,
    max_peso_posicion_pct: float = 25.0,
    ratio_minimo: float = 2.0,
    min_seniales_backtest: int = 5,
    bloquear_backtest_negativo: bool = True,
) -> Dict[str, Any]:
    """
    Audita una propuesta de operación Swing 1D, calcula el tamaño exacto en acciones enteras
    y devuelve el veredicto final (PASS / PASS CON ALERTAS / BLOCK) junto a la boleta lista.
    """
    tk = ticker.strip().upper()
    equity = float(cuenta.get("equity", 0.0))
    cash = float(cuenta.get("cash", 0.0))
    trading_blocked = bool(cuenta.get("trading_blocked", False))

    bloqueos: List[str] = []
    alertas: List[str] = []
    checks: List[Dict[str, str]] = []

    def agregar_check(regla: str, estado: str, detalle: str) -> None:
        checks.append({"Regla": regla, "Estado": estado, "Detalle": detalle})

    # 1. Estado de la cuenta en Alpaca
    if trading_blocked:
        msg = "La cuenta Paper figura bloqueada para operar en Alpaca."
        bloqueos.append(msg)
        agregar_check("Estado Cuenta", "🔴 BLOCK", msg)
    else:
        agregar_check("Estado Cuenta", "🟢 PASS", f"Cuenta habilitada (Equity ${equity:,.2f}).")

    # 2. Integridad de niveles (Stop < Entrada < Take Profit)
    riesgo_accion = round(entry_price - stop_price, 2)
    beneficio_accion = round(tp_price - entry_price, 2)
    if entry_price <= 0 or stop_price <= 0 or riesgo_accion < 0.01 or beneficio_accion < 0.01:
        msg = "Niveles inválidos: debe cumplirse Stop Loss < Entrada < Take Profit (margen mín. $0.01)."
        bloqueos.append(msg)
        agregar_check("Niveles de Precio", "🔴 BLOCK", msg)
        ratio_r = 0.0
        dist_stop_pct = 0.0
    else:
        ratio_r = round(beneficio_accion / riesgo_accion, 2)
        dist_stop_pct = round((riesgo_accion / entry_price) * 100.0, 2)
        agregar_check(
            "Niveles de Precio",
            "🟢 PASS",
            f"Entrada ${entry_price:,.2f} | Stop ${stop_price:,.2f} (-{dist_stop_pct:.2f}%) | TP ${tp_price:,.2f}.",
        )

    # 3. Ratio Riesgo / Beneficio mínimo
    if ratio_r < ratio_minimo:
        msg = f"Ratio actual {ratio_r:.2f}R inferior al mínimo permitido ({ratio_minimo:.1f}R)."
        bloqueos.append(msg)
        agregar_check("Ratio Riesgo/Beneficio", "🔴 BLOCK", msg)
    else:
        agregar_check("Ratio Riesgo/Beneficio", "🟢 PASS", f"Ratio {ratio_r:.2f}R (meta estándar 1:3).")

    # 4. Control de duplicados (posiciones + órdenes en cola)
    simbolos_pos = {str(p.get("symbol", "")).upper() for p in posiciones_abiertas}
    simbolos_ord = {str(o.get("symbol", "")).upper() for o in ordenes_abiertas}
    activos_en_curso = simbolos_pos | simbolos_ord

    if tk in activos_en_curso:
        msg = f"Ya existe una posición u orden pendiente para {tk}. No se permite duplicar."
        bloqueos.append(msg)
        agregar_check("Control Duplicados", "🔴 BLOCK", msg)
    else:
        agregar_check("Control Duplicados", "🟢 PASS", f"Sin exposición previa en {tk}.")

    # 5. Cupo global de posiciones simultáneas
    n_activas = len(activos_en_curso)
    if n_activas >= max_posiciones:
        msg = f"Cupo lleno: {n_activas}/{max_posiciones} activos en curso."
        bloqueos.append(msg)
        agregar_check("Cupo Simultáneo", "🔴 BLOCK", msg)
    else:
        agregar_check("Cupo Simultáneo", "🟢 PASS", f"{n_activas}/{max_posiciones} posiciones/órdenes activas.")

    # 6. Límite de exposición por sector
    mismo_sector = [s for s in activos_en_curso if mapa_sectores.get(s, "") == sector]
    if len(mismo_sector) >= max_por_sector:
        msg = f"Sector '{sector}' al tope ({len(mismo_sector)}/{max_por_sector}: {', '.join(sorted(mismo_sector))})."
        bloqueos.append(msg)
        agregar_check("Límite Sectorial", "🔴 BLOCK", msg)
    else:
        agregar_check("Límite Sectorial", "🟢 PASS", f"Sector '{sector}': {len(mismo_sector)}/{max_por_sector} activos.")

    # 7. Dimensionamiento por Regla del 0.30% (acciones enteras para Bracket GTC)
    riesgo_max_usd = round(equity * (riesgo_pct / 100.0), 2)
    tope_pos_usd = round(equity * (max_peso_posicion_pct / 100.0), 2)

    if riesgo_accion >= 0.01 and entry_price > 0:
        qty_por_riesgo = math.floor(riesgo_max_usd / riesgo_accion)
        qty_por_cash = math.floor(cash / entry_price)
        qty_por_tope = math.floor(tope_pos_usd / entry_price)
        qty_entera = max(0, min(qty_por_riesgo, qty_por_cash, qty_por_tope))
    else:
        qty_por_riesgo = qty_por_cash = qty_por_tope = qty_entera = 0

    inversion_usd = round(qty_entera * entry_price, 2)
    perdida_planeada_usd = round(qty_entera * riesgo_accion, 2)
    ganancia_objetivo_usd = round(qty_entera * beneficio_accion, 2)
    riesgo_real_pct = round((perdida_planeada_usd / equity) * 100.0, 3) if equity > 0 else 0.0
    peso_cuenta_pct = round((inversion_usd / equity) * 100.0, 2) if equity > 0 else 0.0

    if qty_entera < 1:
        if qty_por_riesgo < 1:
            causa = f"el riesgo por acción (${riesgo_accion:,.2f}) supera tu tope de ${riesgo_max_usd:,.2f} ({riesgo_pct:.2f}%)"
        elif qty_por_cash < 1:
            causa = f"efectivo insuficiente (${cash:,.2f}) frente al precio (${entry_price:,.2f})"
        else:
            causa = f"el precio supera el tope por posición ({max_peso_posicion_pct:.0f}% del capital)"
        msg = f"No alcanza para 1 acción entera: {causa}."
        bloqueos.append(msg)
        agregar_check("Tamaño Bracket GTC", "🔴 BLOCK", msg)
    else:
        agregar_check(
            "Tamaño Bracket GTC",
            "🟢 PASS",
            f"{qty_entera} acc. | Inversión ${inversion_usd:,.2f} ({peso_cuenta_pct:.1f}%) | Riesgo -${perdida_planeada_usd:,.2f} ({riesgo_real_pct:.2f}%).",
        )

    # 8. Validación probabilística de la Time Machine (10,000 simulaciones)
    if tm_resultado is None:
        msg = "Ejecuta primero la Time Machine (10,000 simulaciones) antes de habilitar el envío."
        bloqueos.append(msg)
        agregar_check("Filtro Time Machine", "🔴 BLOCK", msg)
        agregar_check(
            "Backtest Histórico (2A)",
            "⚪ PENDIENTE",
            "Se auditará automáticamente al ejecutar la Time Machine.",
        )
    else:
        esp_r = float(tm_resultado.get("esperanza_r", 0.0))
        pct_obj = float(tm_resultado.get("pct_objetivo", 0.0))
        if esp_r <= 0.0:
            msg = f"Esperanza matemática negativa o nula ({esp_r:+.3f}R | TP {pct_obj:.1f}%). Operación descartada."
            bloqueos.append(msg)
            agregar_check("Filtro Time Machine", "🔴 BLOCK", msg)
        elif esp_r < 0.15 or pct_obj < 25.0:
            msg = f"Ventaja marginal ({esp_r:+.3f}R | TP {pct_obj:.1f}%): exige revisión visual estricta."
            alertas.append(msg)
            agregar_check("Filtro Time Machine", "🟡 WARN", msg)
        else:
            agregar_check("Filtro Time Machine", "🟢 PASS", f"Ventaja favorable ({esp_r:+.3f}R | TP {pct_obj:.1f}%).")

        # 9. Validación de Backtest Histórico Real (últimos 2 años)
        bt = tm_resultado.get("backtest_real") or {}
        bt_total = int(bt.get("total", 0))
        bt_obj = int(bt.get("objetivo", 0))
        bt_stop = int(bt.get("stop", 0))
        bt_esp_r = float(bt.get("esperanza_r", 0.0))

        if bt_total < min_seniales_backtest:
            msg = (
                f"Muestra histórica reducida ({bt_total} señales en 2 años; ref. mín. {min_seniales_backtest}). "
                f"Esperanza: {bt_esp_r:+.3f}R ({bt_obj} TP / {bt_stop} SL)."
            )
            alertas.append(msg)
            agregar_check("Backtest Histórico (2A)", "🟡 WARN", msg)
        elif bt_esp_r <= 0.0:
            msg = (
                f"Esperanza histórica negativa o nula ({bt_esp_r:+.3f}R en {bt_total} señales: "
                f"{bt_obj} TP / {bt_stop} SL). Patrón sin respaldo en 2 años."
            )
            if bloquear_backtest_negativo:
                bloqueos.append(msg)
                agregar_check("Backtest Histórico (2A)", "🔴 BLOCK", msg)
            else:
                alertas.append(msg)
                agregar_check("Backtest Histórico (2A)", "🟡 WARN", msg)
        elif bt_obj == 0:
            msg = (
                f"Esperanza histórica positiva ({bt_esp_r:+.3f}R en {bt_total} señales), "
                f"pero con 0 objetivos alcanzados dentro del horizonte ({bt_stop} SL)."
            )
            alertas.append(msg)
            agregar_check("Backtest Histórico (2A)", "🟡 WARN", msg)
        else:
            agregar_check(
                "Backtest Histórico (2A)",
                "🟢 PASS",
                f"Historial favorable ({bt_esp_r:+.3f}R en {bt_total} señales: {bt_obj} TP / {bt_stop} SL).",
            )

    # 10. Alertas preventivas de microestructura (Gap bajista, amplitud de Stop, horario)
    gap_info = detectar_gap_ultima_vela(df_1d)
    if gap_info["alerta_gap"]:
        msg = (
            f"Hueco o caída fuerte en la última vela (Gap {gap_info['gap_pct']:+.2f}%, "
            f"Var 1D {gap_info['var_1d_pct']:+.2f}%). Verifica noticias o Earnings antes de entrar."
        )
        alertas.append(msg)
        agregar_check("Control de Gap / Noticias", "🟡 WARN", msg)
    else:
        agregar_check(
            "Control de Gap / Noticias",
            "🟢 PASS",
            f"Sin gap bajista extremo (Gap {gap_info['gap_pct']:+.2f}%, Var 1D {gap_info['var_1d_pct']:+.2f}%).",
        )

    if dist_stop_pct > 12.0:
        msg = f"Stop amplio (-{dist_stop_pct:.2f}%): volatilidad elevada; confirma que no compras tras un desplome."
        alertas.append(msg)
        agregar_check("Amplitud de Stop", "🟡 WARN", msg)
    elif 0 < dist_stop_pct < 1.5:
        msg = f"Stop muy ajustado (-{dist_stop_pct:.2f}%): alto riesgo de barrido por ruido diario."
        alertas.append(msg)
        agregar_check("Amplitud de Stop", "🟡 WARN", msg)

    if not mercado_abierto:
        msg = "Mercado NY cerrado: una orden Market se ejecutará en la próxima apertura (considera orden Limit)."
        alertas.append(msg)
        agregar_check("Horario de Mercado", "🟡 WARN", msg)

    # Veredicto consolidado
    if bloqueos:
        veredicto = "🔴 BLOCK"
        aprobada = False
    elif alertas:
        veredicto = "🟡 PASS CON ALERTAS"
        aprobada = True
    else:
        veredicto = "🟢 PASS"
        aprobada = True

    return {
        "veredicto": veredicto,
        "aprobada": aprobada,
        "bloqueos": bloqueos,
        "alertas": alertas,
        "checks": checks,
        "gap_info": gap_info,
        "boleta": {
            "ticker": tk,
            "sector": sector,
            "qty_entera": qty_entera,
            "entry_price": round(entry_price, 2),
            "stop_price": round(stop_price, 2),
            "tp_price": round(tp_price, 2),
            "riesgo_accion": riesgo_accion,
            "ratio_r": ratio_r,
            "dist_stop_pct": dist_stop_pct,
            "riesgo_max_usd": riesgo_max_usd,
            "inversion_usd": inversion_usd,
            "perdida_planeada_usd": perdida_planeada_usd,
            "ganancia_objetivo_usd": ganancia_objetivo_usd,
            "riesgo_real_pct": riesgo_real_pct,
            "peso_cuenta_pct": peso_cuenta_pct,
        },
    }
