from typing import Any, Dict, List, Optional
import numpy as np
import pandas as pd


def _clasificar_salida(orden: Dict[str, Any]) -> str:
    """Identifica el tipo de salida según el tipo de orden de venta ejecutada en Alpaca."""
    tipo = str(orden.get("type", "")).lower()
    if tipo == "limit":
        return "🎯 Take Profit (Limit)"
    if tipo in ("stop", "stop_limit"):
        return "🛑 Stop Loss"
    if tipo == "market":
        return "⚡ Cierre Market / Manual"
    return f"Orden ({tipo or 'N/A'})"


def extraer_ejecuciones_completadas(ordenes_cerradas: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Aplana órdenes principales y patas anidadas (legs) que fueron ejecutadas ('filled'),
    eliminando duplicados por ID y ordenándolas cronológicamente.
    """
    por_id: Dict[str, Dict[str, Any]] = {}

    def registrar_si_filled(ord_dict: Dict[str, Any]) -> None:
        if not isinstance(ord_dict, dict):
            return
        oid = str(ord_dict.get("id", "")).strip()
        status = str(ord_dict.get("status", "")).lower()
        filled_qty = float(ord_dict.get("filled_qty") or 0.0)
        filled_px = float(ord_dict.get("filled_avg_price") or 0.0)

        if oid and status == "filled" and filled_qty > 0 and filled_px > 0:
            por_id[oid] = {
                "id": oid,
                "symbol": str(ord_dict.get("symbol", "")).upper(),
                "side": str(ord_dict.get("side", "")).lower(),
                "qty": filled_qty,
                "price": filled_px,
                "type": str(ord_dict.get("type", "")).lower(),
                "filled_at": ord_dict.get("filled_at")
                or ord_dict.get("updated_at")
                or ord_dict.get("submitted_at"),
                "tipo_salida": _clasificar_salida(ord_dict),
            }

    for orden in ordenes_cerradas or []:
        registrar_si_filled(orden)
        for leg in orden.get("legs") or []:
            registrar_si_filled(leg)

    ejecuciones = list(por_id.values())
    for ej in ejecuciones:
        ts = pd.to_datetime(ej["filled_at"], utc=True, errors="coerce")
        ej["ts"] = ts

    ejecuciones = [ej for ej in ejecuciones if pd.notna(ej["ts"])]
    ejecuciones.sort(key=lambda x: x["ts"])
    return ejecuciones


def construir_bitacora_trades(
    ordenes_cerradas: List[Dict[str, Any]],
    mapa_sectores: Optional[Dict[str, str]] = None,
) -> pd.DataFrame:
    """Empareja compras y ventas ejecutadas (FIFO) por ticker para generar la Bitácora de Trades."""
    ejecuciones = extraer_ejecuciones_completadas(ordenes_cerradas)
    if not ejecuciones:
        return pd.DataFrame()

    sectores = mapa_sectores or {}
    inventario: Dict[str, List[Dict[str, Any]]] = {}
    trades_cerrados: List[Dict[str, Any]] = []

    for ej in ejecuciones:
        tk = ej["symbol"]
        side = ej["side"]

        if side == "buy":
            inventario.setdefault(tk, []).append(
                {
                    "qty_restante": float(ej["qty"]),
                    "price": float(ej["price"]),
                    "ts": ej["ts"],
                }
            )
        elif side == "sell":
            lotes = inventario.get(tk, [])
            qty_por_cerrar = float(ej["qty"])
            precio_salida = float(ej["price"])
            ts_salida = ej["ts"]

            while qty_por_cerrar > 1e-6 and lotes:
                lote = lotes[0]
                qty_match = min(qty_por_cerrar, lote["qty_restante"])

                precio_entrada = lote["price"]
                pnl_usd = (precio_salida - precio_entrada) * qty_match
                ret_pct = ((precio_salida - precio_entrada) / precio_entrada) * 100.0
                dias_hold = max(0, int((ts_salida - lote["ts"]).total_seconds() // 86400))

                if pnl_usd > 0.01:
                    resultado = "🟢 Ganadora"
                elif pnl_usd < -0.01:
                    resultado = "🔴 Perdedora"
                else:
                    resultado = "⚪ Breakeven"

                trades_cerrados.append(
                    {
                        "Ticker": tk,
                        "Sector": sectores.get(tk, "Otro"),
                        "Fecha Entrada": lote["ts"].strftime("%Y-%m-%d"),
                        "Fecha Salida": ts_salida.strftime("%Y-%m-%d"),
                        "Días": dias_hold,
                        "Cant.": round(qty_match, 4) if qty_match % 1 else int(round(qty_match)),
                        "Entrada ($)": round(precio_entrada, 2),
                        "Salida ($)": round(precio_salida, 2),
                        "PnL ($)": round(pnl_usd, 2),
                        "Retorno (%)": round(ret_pct, 2),
                        "Tipo Salida": ej["tipo_salida"],
                        "Resultado": resultado,
                    }
                )

                lote["qty_restante"] -= qty_match
                qty_por_cerrar -= qty_match
                if lote["qty_restante"] <= 1e-6:
                    lotes.pop(0)

    if not trades_cerrados:
        return pd.DataFrame()

    df_trades = pd.DataFrame(trades_cerrados)
    return df_trades.sort_values(
        by=["Fecha Salida", "Ticker"],
        ascending=[False, True],
    ).reset_index(drop=True)


def calcular_metricas_bitacora(df_trades: pd.DataFrame) -> Dict[str, Any]:
    """Calcula KPIs de rendimiento sobre la tabla de operaciones cerradas."""
    if df_trades is None or df_trades.empty:
        return {
            "total_trades": 0,
            "ganadoras": 0,
            "perdedoras": 0,
            "win_rate_pct": 0.0,
            "pnl_neto_usd": 0.0,
            "ganancia_prom_usd": 0.0,
            "perdida_prom_usd": 0.0,
            "profit_factor": 0.0,
            "expectativa_usd": 0.0,
            "mejor_trade_usd": 0.0,
            "peor_trade_usd": 0.0,
            "dias_prom": 0.0,
        }

    pnl = df_trades["PnL ($)"].astype(float)
    wins = pnl[pnl > 0.01]
    losses = pnl[pnl < -0.01]

    total = len(df_trades)
    n_wins = int(len(wins))
    n_losses = int(len(losses))
    win_rate = (n_wins / total) * 100.0 if total > 0 else 0.0

    gross_profit = float(wins.sum()) if n_wins > 0 else 0.0
    gross_loss = abs(float(losses.sum())) if n_losses > 0 else 0.0

    if gross_loss > 0:
        profit_factor = round(gross_profit / gross_loss, 2)
    elif gross_profit > 0:
        profit_factor = 99.99
    else:
        profit_factor = 0.0

    return {
        "total_trades": total,
        "ganadoras": n_wins,
        "perdedoras": n_losses,
        "win_rate_pct": round(win_rate, 1),
        "pnl_neto_usd": round(float(pnl.sum()), 2),
        "ganancia_prom_usd": round(float(wins.mean()), 2) if n_wins > 0 else 0.0,
        "perdida_prom_usd": round(float(losses.mean()), 2) if n_losses > 0 else 0.0,
        "profit_factor": profit_factor,
        "expectativa_usd": round(float(pnl.mean()), 2),
        "mejor_trade_usd": round(float(pnl.max()), 2),
        "peor_trade_usd": round(float(pnl.min()), 2),
        "dias_prom": round(float(df_trades["Días"].mean()), 1),
    }


def procesar_curva_equity(historial_equity: Dict[str, Any]) -> pd.DataFrame:
    """Convierte el historial de portafolio de Alpaca en DataFrame con Equity y Drawdown (%)."""
    timestamps = historial_equity.get("timestamp") or []
    equities = historial_equity.get("equity") or []
    pl_list = historial_equity.get("profit_loss") or []

    n = min(len(timestamps), len(equities))
    if n == 0:
        return pd.DataFrame()

    filas: List[Dict[str, Any]] = []
    for i in range(n):
        eq_val = equities[i]
        if eq_val is None or float(eq_val) <= 0:
            continue
        ts = pd.to_datetime(timestamps[i], unit="s", utc=True, errors="coerce")
        if pd.isna(ts):
            continue
        pl_val = float(pl_list[i]) if i < len(pl_list) and pl_list[i] is not None else 0.0
        filas.append(
            {
                "Fecha": ts.tz_localize(None),
                "Equity ($)": round(float(eq_val), 2),
                "PnL Diario ($)": round(pl_val, 2),
            }
        )

    if not filas:
        return pd.DataFrame()

    df_eq = pd.DataFrame(filas).sort_values("Fecha").reset_index(drop=True)
    pico = df_eq["Equity ($)"].cummax()
    df_eq["Drawdown (%)"] = np.where(
        pico > 0,
        ((df_eq["Equity ($)"] - pico) / pico) * 100.0,
        0.0,
    ).round(2)
    return df_eq
