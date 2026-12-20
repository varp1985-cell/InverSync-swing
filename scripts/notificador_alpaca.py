import html
import json
import os
import smtplib
import ssl
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo
import requests

PAPER_BASE_URL = "https://paper-api.alpaca.markets"
STATE_FILE = Path("scripts/estado_notificaciones.json")
TZ_LOCAL = ZoneInfo("America/New_York")

# Directorio corporativo alineado con app_swing.py
NOMBRES_EMPRESAS: Dict[str, str] = {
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
    "TTWO": "Take-Two Interactive",
    "AMD": "Advanced Micro Devices",
    "AVGO": "Broadcom Inc.",
    "DIS": "Walt Disney Co.",
    "UBER": "Uber Technologies",
    "PLTR": "Palantir Technologies",
    "COST": "Costco Wholesale",
    "HD": "Home Depot Inc.",
    "PEP": "PepsiCo Inc.",
    "SPY": "SPDR S&P 500 ETF",
}


def _headers_alpaca(api_key: str, secret_key: str) -> Dict[str, str]:
    return {
        "APCA-API-KEY-ID": api_key,
        "APCA-API-SECRET-KEY": secret_key,
        "Accept": "application/json",
    }


def obtener_cuenta(api_key: str, secret_key: str) -> Dict[str, Any]:
    resp = requests.get(
        f"{PAPER_BASE_URL}/v2/account",
        headers=_headers_alpaca(api_key, secret_key),
        timeout=15,
    )
    resp.raise_for_status()
    return resp.json()


def obtener_posiciones(api_key: str, secret_key: str) -> List[Dict[str, Any]]:
    try:
        resp = requests.get(
            f"{PAPER_BASE_URL}/v2/positions",
            headers=_headers_alpaca(api_key, secret_key),
            timeout=15,
        )
        resp.raise_for_status()
        return resp.json()
    except Exception:
        return []


def obtener_ordenes_recientes(api_key: str, secret_key: str, limit: int = 60) -> List[Dict[str, Any]]:
    resp = requests.get(
        f"{PAPER_BASE_URL}/v2/orders",
        headers=_headers_alpaca(api_key, secret_key),
        params={"status": "all", "nested": "true", "direction": "desc", "limit": limit},
        timeout=15,
    )
    resp.raise_for_status()
    return resp.json()


def cargar_estado() -> List[str]:
    if not STATE_FILE.exists():
        return []
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        ids = data.get("notified_ids", [])
        return [str(i) for i in ids if i]
    except Exception:
        return []


def guardar_estado(notified_ids: List[str]) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "updated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "notified_ids": notified_ids[-500:],
    }
    STATE_FILE.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _parsear_fecha(iso_str: Optional[str]) -> Optional[datetime]:
    if not iso_str:
        return None
    try:
        return datetime.fromisoformat(str(iso_str).replace("Z", "+00:00"))
    except Exception:
        return None


def _formatear_hora_local(dt: Optional[datetime]) -> str:
    if dt is None:
        return "N/A"
    return dt.astimezone(TZ_LOCAL).strftime("%Y-%m-%d · %I:%M:%S %p (NY)")


def _formatear_qty(qty: float) -> str:
    return str(int(qty)) if qty % 1 == 0 else f"{qty:.4f}"


def _nombre_empresa(ticker: str) -> str:
    tk = str(ticker or "").strip().upper()
    return NOMBRES_EMPRESAS.get(tk, "US Equity · Alpaca Paper")


def _extraer_sl_tp(orden_padre: Dict[str, Any]) -> Tuple[Optional[float], Optional[float]]:
    sl_px: Optional[float] = None
    tp_px: Optional[float] = None
    for leg in orden_padre.get("legs") or []:
        tipo = str(leg.get("type", "")).lower()
        if tipo == "limit" and leg.get("limit_price"):
            tp_px = float(leg["limit_price"])
        elif tipo in ("stop", "stop_limit") and leg.get("stop_price"):
            sl_px = float(leg["stop_price"])
    return sl_px, tp_px


def _buscar_ultima_compra_previa(
    ordenes: List[Dict[str, Any]],
    symbol: str,
    antes_de: datetime,
) -> Tuple[Optional[float], Optional[float], Optional[float]]:
    """Respaldo para cierres manuales a mercado: busca la compra ejecutada previa del mismo ticker."""
    mejor_dt: Optional[datetime] = None
    mejor_px: Optional[float] = None
    mejor_sl: Optional[float] = None
    mejor_tp: Optional[float] = None

    for o in ordenes:
        if str(o.get("symbol", "")).upper() != symbol:
            continue
        if str(o.get("side", "")).lower() != "buy":
            continue
        if str(o.get("status", "")).lower() != "filled":
            continue
        px = float(o.get("filled_avg_price") or 0.0)
        dt = _parsear_fecha(o.get("filled_at") or o.get("updated_at") or o.get("submitted_at"))
        if px > 0 and dt is not None and dt <= antes_de:
            if mejor_dt is None or dt > mejor_dt:
                mejor_dt = dt
                mejor_px = px
                mejor_sl, mejor_tp = _extraer_sl_tp(o)

    return mejor_px, mejor_sl, mejor_tp


def recolectar_ejecuciones_nuevas(
    ordenes: List[Dict[str, Any]],
    ya_notificadas: set,
    dias_ventana: int = 7,
) -> List[Dict[str, Any]]:
    ahora = datetime.now(timezone.utc)
    limite_fecha = ahora - timedelta(days=dias_ventana)
    encontradas: Dict[str, Dict[str, Any]] = {}

    def evaluar(ord_dict: Dict[str, Any], padre: Optional[Dict[str, Any]] = None) -> None:
        oid = str(ord_dict.get("id", "")).strip()
        if not oid or oid in ya_notificadas:
            return
        if str(ord_dict.get("status", "")).lower() != "filled":
            return

        qty = float(ord_dict.get("filled_qty") or 0.0)
        price = float(ord_dict.get("filled_avg_price") or 0.0)
        if qty <= 0 or price <= 0:
            return

        dt_fill = _parsear_fecha(
            ord_dict.get("filled_at")
            or ord_dict.get("updated_at")
            or ord_dict.get("submitted_at")
        )
        if dt_fill is None or dt_fill < limite_fecha:
            return

        sym = str(ord_dict.get("symbol", "")).upper()
        side = str(ord_dict.get("side", "")).lower()

        if padre is None:
            sl_px, tp_px = _extraer_sl_tp(ord_dict)
            precio_entrada_padre = None
            if side == "sell":
                precio_entrada_padre, sl_prev, tp_prev = _buscar_ultima_compra_previa(ordenes, sym, dt_fill)
                sl_px = sl_px or sl_prev
                tp_px = tp_px or tp_prev
        else:
            sl_px, tp_px = _extraer_sl_tp(padre)
            precio_entrada_padre = (
                float(padre["filled_avg_price"]) if padre.get("filled_avg_price") else None
            )

        encontradas[oid] = {
            "id": oid,
            "symbol": sym,
            "empresa": _nombre_empresa(sym),
            "side": side,
            "type": str(ord_dict.get("type", "")).lower(),
            "qty": qty,
            "price": price,
            "dt_fill": dt_fill,
            "sl_px": sl_px,
            "tp_px": tp_px,
            "precio_entrada_padre": precio_entrada_padre,
        }

    for orden in ordenes:
        evaluar(orden, padre=None)
        for leg in orden.get("legs") or []:
            evaluar(leg, padre=orden)

    lista = list(encontradas.values())
    lista.sort(key=lambda x: x["dt_fill"])
    return lista


def _envolver_plantilla_html(
    preheader: str,
    badge_texto: str,
    badge_bg: str,
    badge_borde: str,
    badge_color: str,
    acento_hex: str,
    titulo_principal: str,
    subtitulo: str,
    bloque_central_html: str,
    cuenta: Dict[str, Any],
    footer_extra: str = "",
) -> str:
    """Construye un correo HTML con tablas inline compatible con Gmail Web, iOS y Android."""
    acct_num = html.escape(str(cuenta.get("account_number", "N/A")))
    acct_status = html.escape(str(cuenta.get("status", "ACTIVE")).upper())
    equity = float(cuenta.get("equity") or 0.0)
    cash = float(cuenta.get("cash") or 0.0)
    riesgo_1r = equity * 0.003
    app_url = os.environ.get("INVERSYNC_APP_URL", "").strip()

    boton_html = ""
    if app_url.startswith("http"):
        url_segura = html.escape(app_url, quote=True)
        boton_html = f"""
        <tr>
            <td style="padding:4px 24px 20px 24px;text-align:center;background-color:#131926;">
                <a href="{url_segura}" style="display:inline-block;background-color:#1D8A7E;border:1px solid #26A69A;color:#FFFFFF;text-decoration:none;font-weight:700;font-size:13px;padding:11px 22px;border-radius:8px;">
                    Abrir Terminal InverSync Swing
                </a>
            </td>
        </tr>
        """

    return f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="color-scheme" content="dark light">
<title>{html.escape(titulo_principal)}</title>
</head>
<body style="margin:0;padding:0;background-color:#0B0F17;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;color:#E6EDF3;">
<div style="display:none;max-height:0;overflow:hidden;mso-hide:all;font-size:1px;line-height:1px;color:#0B0F17;">
    {html.escape(preheader)}
</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background-color:#0B0F17;padding:24px 12px;">
    <tr>
        <td align="center">
            <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="max-width:600px;background-color:#131926;border:1px solid #263147;border-top:4px solid {acento_hex};border-radius:12px;overflow:hidden;">
                <tr>
                    <td style="padding:18px 24px 14px 24px;border-bottom:1px solid #20293C;background-color:#101521;">
                        <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
                            <tr>
                                <td align="left" valign="middle">
                                    <span style="font-size:18px;font-weight:800;color:#F0F6FC;letter-spacing:-0.01em;">
                                        Inver<span style="color:#26A69A;">Sync</span>
                                    </span>
                                    <span style="font-size:12px;color:#8B949E;margin-left:6px;">· Swing Engine 1D</span>
                                </td>
                                <td align="right" valign="middle">
                                    <span style="display:inline-block;padding:4px 10px;border-radius:999px;background-color:#292012;border:1px solid #78551B;color:#FBBF24;font-size:10.5px;font-weight:700;letter-spacing:0.05em;">
                                        PAPER #{acct_num}
                                    </span>
                                </td>
                            </tr>
                        </table>
                    </td>
                </tr>
                <tr>
                    <td style="padding:22px 24px 12px 24px;background-color:#131926;">
                        <div style="margin-bottom:10px;">
                            <span style="display:inline-block;padding:5px 12px;border-radius:6px;background-color:{badge_bg};border:1px solid {badge_borde};color:{badge_color};font-size:11.5px;font-weight:800;letter-spacing:0.05em;text-transform:uppercase;">
                                {html.escape(badge_texto)}
                            </span>
                        </div>
                        <div style="font-size:21px;font-weight:800;color:#F8FAFC;line-height:1.25;">
                            {html.escape(titulo_principal)}
                        </div>
                        <div style="font-size:13px;color:#94A3B8;margin-top:5px;line-height:1.45;">
                            {html.escape(subtitulo)}
                        </div>
                    </td>
                </tr>
                <tr>
                    <td style="padding:6px 24px 18px 24px;background-color:#131926;">
                        {bloque_central_html}
                    </td>
                </tr>
                {boton_html}
                <tr>
                    <td style="padding:16px 24px;background-color:#0F141F;border-top:1px solid #20293C;">
                        <div style="font-size:10.5px;font-weight:700;text-transform:uppercase;letter-spacing:0.06em;color:#8B949E;margin-bottom:10px;">
                            Telemetría Cuenta Alpaca Paper ({acct_status})
                        </div>
                        <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
                            <tr>
                                <td width="34%" style="padding-right:8px;">
                                    <div style="font-size:11px;color:#8B949E;">Capital (Equity)</div>
                                    <div style="font-size:15px;font-weight:700;color:#F0F6FC;font-family:Consolas,Monaco,monospace;margin-top:2px;">
                                        ${equity:,.2f}
                                    </div>
                                </td>
                                <td width="33%" style="padding-right:8px;">
                                    <div style="font-size:11px;color:#8B949E;">Efectivo Disponible</div>
                                    <div style="font-size:15px;font-weight:700;color:#CBD5E1;font-family:Consolas,Monaco,monospace;margin-top:2px;">
                                        ${cash:,.2f}
                                    </div>
                                </td>
                                <td width="33%">
                                    <div style="font-size:11px;color:#8B949E;">Presupuesto 1R (0.30%)</div>
                                    <div style="font-size:15px;font-weight:700;color:#26A69A;font-family:Consolas,Monaco,monospace;margin-top:2px;">
                                        ${riesgo_1r:,.2f}
                                    </div>
                                </td>
                            </tr>
                        </table>
                    </td>
                </tr>
                <tr>
                    <td style="padding:12px 24px 16px 24px;background-color:#0C1019;border-top:1px solid #1A2233;font-size:11px;color:#6E7681;line-height:1.5;">
                        Monitor automático en la nube · InverSync Swing Engine (Gráficos Diarios 1D).
                        {html.escape(footer_extra)}
                    </td>
                </tr>
            </table>
        </td>
    </tr>
</table>
</body>
</html>"""


def _fila_tabla_detalle(etiqueta: str, valor_html: str, ultimo: bool = False) -> str:
    borde = "" if ultimo else "border-bottom:1px solid #222B3E;"
    return f"""
    <tr>
        <td style="padding:10px 14px;{borde}font-size:13px;color:#94A3B8;background-color:#171F30;" align="left">{html.escape(etiqueta)}</td>
        <td style="padding:10px 14px;{borde}font-size:13.5px;font-weight:700;color:#F0F6FC;background-color:#171F30;font-family:Consolas,Monaco,monospace;" align="right">{valor_html}</td>
    </tr>
    """


def construir_mensaje_ejecucion(ej: Dict[str, Any], cuenta: Dict[str, Any]) -> Tuple[str, str, str]:
    """Devuelve (asunto, cuerpo_texto_plano, cuerpo_html) para una orden ejecutada."""
    tk = ej["symbol"]
    empresa = ej.get("empresa") or _nombre_empresa(tk)
    qty = float(ej["qty"])
    qty_txt = _formatear_qty(qty)
    px = float(ej["price"])
    total = qty * px
    hora_txt = _formatear_hora_local(ej["dt_fill"])
    equity = float(cuenta.get("equity") or 0.0)
    cash = float(cuenta.get("cash") or 0.0)
    peso_pct = (total / equity * 100.0) if equity > 0 else 0.0

    # ---------------- CASO 1: COMPRA EJECUTADA ----------------
    if ej["side"] == "buy":
        asunto = f"[InverSync] COMPRA EJECUTADA: {qty_txt} {tk} @ ${px:,.2f}"
        sl_px = ej.get("sl_px")
        tp_px = ej.get("tp_px")

        riesgo_usd_txt = "N/A"
        meta_usd_txt = "N/A"
        ratio_txt = ""
        pct_bar_risk = 34
        pct_bar_tp = 66

        if sl_px and sl_px < px:
            riesgo_acc = px - sl_px
            riesgo_tot = riesgo_acc * qty
            dist_sl_pct = (riesgo_acc / px) * 100.0
            riesgo_usd_txt = f"${sl_px:,.2f} (-{dist_sl_pct:.2f}% · -${riesgo_tot:,.2f})"
            if tp_px and tp_px > px:
                benef_acc = tp_px - px
                benef_tot = benef_acc * qty
                ratio_r = benef_acc / max(0.01, riesgo_acc)
                ratio_txt = f" ({ratio_r:.2f}R)"
                meta_usd_txt = f"${tp_px:,.2f} (+${benef_tot:,.2f} · +{ratio_r:.2f}R)"
                pct_bar_risk = max(15, min(65, int(round((1.0 / (1.0 + ratio_r)) * 100))))
                pct_bar_tp = 100 - pct_bar_risk
        elif tp_px:
            meta_usd_txt = f"${tp_px:,.2f}"

        preheader = (
            f"Entrada activa en {tk} ({empresa}): {qty_txt} acc. @ ${px:,.2f} (${total:,.2f}) | "
            f"SL: {f'${sl_px:,.2f}' if sl_px else 'N/A'} · TP1: {f'${tp_px:,.2f}' if tp_px else 'N/A'}"
        )

        filas = [
            _fila_tabla_detalle("Activo", f"{html.escape(tk)} · <span style='font-weight:500;color:#CBD5E1;font-family:sans-serif;'>{html.escape(empresa)}</span>"),
            _fila_tabla_detalle("Acciones Ejecutadas", f"{qty_txt} acc."),
            _fila_tabla_detalle("Precio de Entrada", f"<span style='color:#93C5FD;'>${px:,.2f}</span>"),
            _fila_tabla_detalle("Capital Desplegado", f"${total:,.2f} <span style='color:#8B949E;font-weight:500;'>({peso_pct:.1f}% cuenta)</span>"),
            _fila_tabla_detalle("Stop Loss Activo (-1R)", f"<span style='color:#FCA5A5;'>{html.escape(riesgo_usd_txt)}</span>"),
            _fila_tabla_detalle("Take Profit Activo (TP1)", f"<span style='color:#6EE7B7;'>{html.escape(meta_usd_txt)}</span>"),
            _fila_tabla_detalle("Hora de Ejecución", html.escape(hora_txt), ultimo=True),
        ]

        barra_bracket = ""
        if sl_px and tp_px and tp_px > px > sl_px:
            barra_bracket = f"""
            <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin-top:14px;background-color:#101521;border:1px solid #222B3E;border-radius:9px;padding:12px 14px;">
                <tr>
                    <td>
                        <div style="font-size:11px;color:#94A3B8;margin-bottom:6px;font-weight:600;">
                            Mapa de Protección Bracket OCO Activado{html.escape(ratio_txt)}
                        </div>
                        <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="height:8px;border-radius:999px;overflow:hidden;">
                            <tr>
                                <td width="{pct_bar_risk}%" style="background-color:#EF4444;height:8px;font-size:1px;line-height:1px;">&nbsp;</td>
                                <td width="{pct_bar_tp}%" style="background-color:#10B981;height:8px;font-size:1px;line-height:1px;">&nbsp;</td>
                            </tr>
                        </table>
                        <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin-top:6px;font-size:11.5px;font-family:Consolas,Monaco,monospace;">
                            <tr>
                                <td align="left" style="color:#FCA5A5;">SL ${sl_px:,.2f}</td>
                                <td align="center" style="color:#93C5FD;">Entrada ${px:,.2f}</td>
                                <td align="right" style="color:#6EE7B7;font-weight:700;">TP1 ${tp_px:,.2f}</td>
                            </tr>
                        </table>
                    </td>
                </tr>
            </table>
            """

        bloque_html = f"""
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background-color:#171F30;border:1px solid #263249;border-radius:10px;overflow:hidden;">
            {''.join(filas)}
        </table>
        {barra_bracket}
        """

        cuerpo_html = _envolver_plantilla_html(
            preheader=preheader,
            badge_texto="COMPRA EJECUTADA · EN MERCADO",
            badge_bg="#112E2B",
            badge_borde="#1E6B62",
            badge_color="#5EEAD4",
            acento_hex="#26A69A",
            titulo_principal=f"{tk} ({empresa}) · {qty_txt} acc. @ ${px:,.2f}",
            subtitulo="Tu orden de entrada se llenó en Alpaca Paper y las órdenes de protección quedaron activas.",
            bloque_central_html=bloque_html,
            cuenta=cuenta,
            footer_extra=f"ID de orden: {ej['id']}",
        )

        cuerpo_txt = "\n".join(
            [
                f"COMPRA EJECUTADA EN ALPACA PAPER — {tk} ({empresa})",
                f"Cantidad: {qty_txt} acciones",
                f"Precio ejecutado: ${px:,.2f}",
                f"Capital desplegado: ${total:,.2f} ({peso_pct:.1f}%)",
                f"Stop Loss activo: {riesgo_usd_txt}",
                f"Take Profit activo: {meta_usd_txt}",
                f"Hora: {hora_txt}",
                "",
                f"Cuenta Paper -> Equity: ${equity:,.2f} | Efectivo: ${cash:,.2f}",
                f"ID de orden: {ej['id']}",
            ]
        )
        return asunto, cuerpo_txt, cuerpo_html

    # ---------------- CASO 2: SALIDA (TAKE PROFIT / STOP LOSS / CIERRE MANUAL) ----------------
    tipo = ej["type"]
    if tipo == "limit":
        etiqueta = "TAKE PROFIT ALCANZADO"
        etiqueta_corta = "TAKE PROFIT"
        acento = "#10B981"
        badge_bg = "#0F2E22"
        badge_borde = "#196B49"
        badge_col = "#6EE7B7"
        sub = "Tu orden límite de toma de ganancias cerró la posición automáticamente en Alpaca Paper."
    elif tipo in ("stop", "stop_limit"):
        etiqueta = "STOP LOSS EJECUTADO"
        etiqueta_corta = "STOP LOSS"
        acento = "#EF4444"
        badge_bg = "#31161B"
        badge_borde = "#7A2430"
        badge_col = "#FCA5A5"
        sub = "Tu protección de riesgo cerró la posición respetando el presupuesto máximo configurado."
    else:
        etiqueta = "CIERRE A MERCADO EJECUTADO"
        etiqueta_corta = "VENTA EJECUTADA"
        acento = "#38BDF8"
        badge_bg = "#12273B"
        badge_borde = "#1F5785"
        badge_col = "#7DD3FC"
        sub = "Se completó la venta a mercado de tu posición en Alpaca Paper."

    entrada = ej.get("precio_entrada_padre")
    sl_ref = ej.get("sl_px")
    pnl_banner_html = ""
    pnl_asunto_suf = ""
    filas_pnl: List[str] = []
    resumen_pnl_txt = ""

    if entrada and entrada > 0:
        pnl_usd = (px - entrada) * qty
        pnl_pct = ((px - entrada) / entrada) * 100.0
        impacto_eq_pct = (pnl_usd / equity * 100.0) if equity > 0 else 0.0
        color_res = "#34D399" if pnl_usd >= 0 else "#F87171"
        bg_res = "#0E261E" if pnl_usd >= 0 else "#2B1419"
        borde_res = "#1B5E43" if pnl_usd >= 0 else "#6E232E"

        mult_r_txt = ""
        if sl_ref and entrada > sl_ref:
            riesgo_u = entrada - sl_ref
            mult_r = (px - entrada) / riesgo_u
            mult_r_txt = f" · {mult_r:+.2f}R"

        signo_usd = f"+${pnl_usd:,.2f}" if pnl_usd >= 0 else f"-${abs(pnl_usd):,.2f}"
        pnl_asunto_suf = f" ({signo_usd})"
        pnl_banner_html = f"""
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin-bottom:14px;background-color:{bg_res};border:1px solid {borde_res};border-radius:10px;">
            <tr>
                <td style="padding:14px 16px;" align="left">
                    <div style="font-size:11px;text-transform:uppercase;letter-spacing:0.06em;color:#CBD5E1;font-weight:700;">
                        Resultado Realizado de la Operación
                    </div>
                    <div style="font-size:24px;font-weight:800;color:{color_res};font-family:Consolas,Monaco,monospace;margin-top:4px;">
                        {signo_usd} USD <span style="font-size:15px;">({pnl_pct:+.2f}%{html.escape(mult_r_txt)})</span>
                    </div>
                    <div style="font-size:12px;color:#94A3B8;margin-top:3px;">
                        Impacto neto sobre el capital total: <b style="color:#E6EDF3;">{impacto_eq_pct:+.2f}%</b>
                    </div>
                </td>
            </tr>
        </table>
        """
        filas_pnl.append(_fila_tabla_detalle("Precio de Entrada Original", f"${entrada:,.2f}"))
        resumen_pnl_txt = f"Entrada original: ${entrada:,.2f} | Resultado: {signo_usd} ({pnl_pct:+.2f}%{mult_r_txt})"

    asunto = f"[InverSync] {etiqueta_corta}: {qty_txt} {tk} @ ${px:,.2f}{pnl_asunto_suf}"
    preheader = (
        f"{etiqueta} en {tk} ({empresa}) @ ${px:,.2f}. "
        f"{resumen_pnl_txt} | Capital Paper: ${equity:,.2f}"
    ).strip()

    filas_salida = (
        [
            _fila_tabla_detalle("Activo", f"{html.escape(tk)} · <span style='font-weight:500;color:#CBD5E1;font-family:sans-serif;'>{html.escape(empresa)}</span>"),
            _fila_tabla_detalle("Acciones Liquidadas", f"{qty_txt} acc."),
        ]
        + filas_pnl
        + [
            _fila_tabla_detalle("Precio de Salida", f"<span style='color:{badge_col};'>${px:,.2f}</span>"),
            _fila_tabla_detalle("Monto Total Liquidado", f"${total:,.2f}"),
            _fila_tabla_detalle("Hora de Ejecución", html.escape(hora_txt), ultimo=True),
        ]
    )

    bloque_salida_html = f"""
    {pnl_banner_html}
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background-color:#171F30;border:1px solid #263249;border-radius:10px;overflow:hidden;">
        {''.join(filas_salida)}
    </table>
    """

    cuerpo_html = _envolver_plantilla_html(
        preheader=preheader,
        badge_texto=etiqueta,
        badge_bg=badge_bg,
        badge_borde=badge_borde,
        badge_color=badge_col,
        acento_hex=acento,
        titulo_principal=f"{tk} ({empresa}) · Salida @ ${px:,.2f}",
        subtitulo=sub,
        bloque_central_html=bloque_salida_html,
        cuenta=cuenta,
        footer_extra=f"ID de orden: {ej['id']}",
    )

    lineas_txt = [
        f"{etiqueta} EN ALPACA PAPER — {tk} ({empresa})",
        f"Cantidad: {qty_txt} acciones",
        f"Precio salida: ${px:,.2f}",
        f"Monto liquidado: ${total:,.2f}",
    ]
    if resumen_pnl_txt:
        lineas_txt.append(resumen_pnl_txt)
    lineas_txt.extend(
        [
            f"Hora: {hora_txt}",
            "",
            f"Cuenta Paper -> Equity: ${equity:,.2f} | Efectivo: ${cash:,.2f}",
            f"ID de orden: {ej['id']}",
        ]
    )
    return asunto, "\n".join(lineas_txt), cuerpo_html


def construir_mensaje_prueba(
    cuenta: Dict[str, Any],
    posiciones: List[Dict[str, Any]],
    ordenes: List[Dict[str, Any]],
) -> Tuple[str, str, str]:
    """Construye el reporte ejecutivo HTML + Texto cuando se lanza Run workflow en modo prueba."""
    abiertas = [
        o
        for o in ordenes
        if str(o.get("status", "")).lower() in ("new", "accepted", "partially_filled", "pending_new")
        and str(o.get("side", "")).lower() == "buy"
    ]

    if posiciones:
        filas_p = []
        for idx_p, p in enumerate(posiciones):
            sym = str(p.get("symbol", "")).upper()
            qty_p = _formatear_qty(float(p.get("qty") or 0))
            ent_p = float(p.get("avg_entry_price") or 0)
            act_p = float(p.get("current_price") or ent_p)
            pnl_p = float(p.get("unrealized_pl") or 0)
            col_p = "#34D399" if pnl_p >= 0 else "#F87171"
            signo_p = f"+${pnl_p:,.2f}" if pnl_p >= 0 else f"-${abs(pnl_p):,.2f}"
            filas_p.append(
                _fila_tabla_detalle(
                    f"{sym} ({_nombre_empresa(sym)}) · {qty_p} acc.",
                    f"Ent. ${ent_p:,.2f} -> Act. ${act_p:,.2f} (<span style='color:{col_p};'>{signo_p}</span>)",
                    ultimo=(idx_p == len(posiciones) - 1),
                )
            )
        pos_html = "".join(filas_p)
    else:
        pos_html = """
        <tr>
            <td style="padding:12px 14px;font-size:13px;color:#8B949E;background-color:#171F30;">Sin posiciones abiertas en mercado actualmente.</td>
        </tr>
        """

    resumen_cola_txt: List[str] = []
    if abiertas:
        filas_o = []
        for idx_o, o in enumerate(abiertas):
            sym_o = str(o.get("symbol", "")).upper()
            sl_px, tp_px = _extraer_sl_tp(o)
            lim = f"${float(o['limit_price']):,.2f}" if o.get("limit_price") else "Market"
            sl_t = f"${sl_px:,.2f}" if sl_px else "N/A"
            tp_t = f"${tp_px:,.2f}" if tp_px else "N/A"
            filas_o.append(
                _fila_tabla_detalle(
                    f"{sym_o} · BUY {o.get('qty')} @ {lim} [{str(o.get('status', '')).upper()}]",
                    f"<span style='color:#FCA5A5;'>SL {sl_t}</span> · <span style='color:#6EE7B7;'>TP1 {tp_t}</span>",
                    ultimo=(idx_o == len(abiertas) - 1),
                )
            )
            resumen_cola_txt.append(f"- {sym_o}: BUY {o.get('qty')} @ {lim} (SL: {sl_t} | TP1: {tp_t})")
        cola_html = "".join(filas_o)
    else:
        cola_html = """
        <tr>
            <td style="padding:12px 14px;font-size:13px;color:#8B949E;background-color:#171F30;">Sin órdenes pendientes en cola en este momento.</td>
        </tr>
        """

    equity = float(cuenta.get("equity") or 0.0)
    cash = float(cuenta.get("cash") or 0.0)
    hora_ny = _formatear_hora_local(datetime.now(timezone.utc))

    bloque_html = f"""
    <div style="font-size:11.5px;font-weight:700;text-transform:uppercase;letter-spacing:0.05em;color:#94A3B8;margin:4px 0 8px 0;">
        Posiciones Activas en Mercado ({len(posiciones)})
    </div>
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background-color:#171F30;border:1px solid #263249;border-radius:10px;overflow:hidden;margin-bottom:14px;">
        {pos_html}
    </table>

    <div style="font-size:11.5px;font-weight:700;text-transform:uppercase;letter-spacing:0.05em;color:#94A3B8;margin:4px 0 8px 0;">
        Órdenes Bracket en Cola ({len(abiertas)})
    </div>
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background-color:#171F30;border:1px solid #263249;border-radius:10px;overflow:hidden;">
        {cola_html}
    </table>
    """

    asunto = f"[InverSync] Monitor Activo · Equity ${equity:,.2f} ({len(posiciones)} pos / {len(abiertas)} en cola)"
    preheader = (
        f"Conexión verificada con Alpaca Paper. Capital: ${equity:,.2f} | "
        f"{len(posiciones)} posiciones activas y {len(abiertas)} órdenes en cola."
    )
    cuerpo_html = _envolver_plantilla_html(
        preheader=preheader,
        badge_texto="DIAGNÓSTICO DEL MONITOR · CONEXIÓN ACTIVA",
        badge_bg="#12273B",
        badge_borde="#1F5785",
        badge_color="#7DD3FC",
        acento_hex="#26A69A",
        titulo_principal="Reporte de Estado · InverSync Swing Engine",
        subtitulo=f"Verificación manual completada el {hora_ny}. El monitor revisa ejecuciones cada 15 min (Lun–Vie).",
        bloque_central_html=bloque_html,
        cuenta=cuenta,
    )

    cola_txt = "\n".join(resumen_cola_txt) if resumen_cola_txt else "Sin órdenes pendientes en cola."
    cuerpo_txt = (
        "REPORTE DE ESTADO — INVERSYNC SWING ENGINE\n\n"
        f"Cuenta Paper: #{cuenta.get('account_number', 'N/A')} ({cuenta.get('status', 'N/A')})\n"
        f"Capital (Equity): ${equity:,.2f} | Efectivo: ${cash:,.2f}\n"
        f"Posiciones abiertas: {len(posiciones)}\n\n"
        f"Órdenes Bracket en cola:\n{cola_txt}\n"
    )
    return asunto, cuerpo_txt, cuerpo_html


def enviar_correo(
    sender: str,
    app_password: str,
    receiver: str,
    asunto: str,
    cuerpo_texto: str,
    cuerpo_html: Optional[str] = None,
) -> None:
    msg = EmailMessage()
    msg["From"] = f"InverSync Swing Engine <{sender}>"
    msg["To"] = receiver
    msg["Subject"] = asunto
    msg.set_content(cuerpo_texto)
    if cuerpo_html:
        msg.add_alternative(cuerpo_html, subtype="html")

    contexto = ssl.create_default_context()
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=contexto, timeout=20) as smtp:
        smtp.login(sender, app_password)
        smtp.send_message(msg)


def main() -> None:
    api_key = os.environ.get("ALPACA_API_KEY", "").strip()
    secret_key = os.environ.get("ALPACA_SECRET_KEY", "").strip()
    email_sender = os.environ.get("EMAIL_SENDER", "").strip()
    email_pass = os.environ.get("EMAIL_APP_PASSWORD", "").replace(" ", "").strip()
    email_receiver = os.environ.get("EMAIL_RECEIVER", "").strip() or email_sender
    modo_prueba = os.environ.get("MODO_PRUEBA", "").strip().lower() == "true"

    faltantes = [
        nombre
        for nombre, val in [
            ("ALPACA_API_KEY", api_key),
            ("ALPACA_SECRET_KEY", secret_key),
            ("EMAIL_SENDER", email_sender),
            ("EMAIL_APP_PASSWORD", email_pass),
        ]
        if not val
    ]
    if faltantes:
        raise RuntimeError(f"Faltan secretos en GitHub Actions: {', '.join(faltantes)}")

    cuenta = obtener_cuenta(api_key, secret_key)
    ordenes = obtener_ordenes_recientes(api_key, secret_key, limit=60)

    if modo_prueba:
        posiciones = obtener_posiciones(api_key, secret_key)
        asunto, cuerpo_txt, cuerpo_html = construir_mensaje_prueba(cuenta, posiciones, ordenes)
        enviar_correo(
            sender=email_sender,
            app_password=email_pass,
            receiver=email_receiver,
            asunto=asunto,
            cuerpo_texto=cuerpo_txt,
            cuerpo_html=cuerpo_html,
        )
        print("Correo HTML de prueba enviado correctamente.")
        return

    notified_ids = cargar_estado()
    nuevas = recolectar_ejecuciones_nuevas(ordenes, set(notified_ids))

    if not nuevas:
        print("Sin nuevas ejecuciones en Alpaca Paper.")
        return

    for ej in nuevas:
        asunto, cuerpo_txt, cuerpo_html = construir_mensaje_ejecucion(ej, cuenta)
        enviar_correo(
            sender=email_sender,
            app_password=email_pass,
            receiver=email_receiver,
            asunto=asunto,
            cuerpo_texto=cuerpo_txt,
            cuerpo_html=cuerpo_html,
        )
        notified_ids.append(ej["id"])
        print(f"Notificación HTML enviada: {asunto}")

    guardar_estado(notified_ids)


if __name__ == "__main__":
    main()
