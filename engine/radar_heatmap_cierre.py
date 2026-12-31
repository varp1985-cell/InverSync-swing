"""
Vigilante diario al cierre 1D + Zonas HeatMap para InverSync Swing Trading.
Corre de forma independiente en GitHub Actions (.github/workflows/radar_cierre_1d.yml)
sin interferir con scripts/notificador_alpaca.py.
"""

from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import formataddr
import html
import inspect
import json
import math
import os
from pathlib import Path
import smtplib
import ssl
import sys
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

import pandas as pd

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from engine.alpaca_broker import AlpacaPaperBroker
from engine.heatmap_4d import (
    MAPA_SECTOR_A_ETF,
    NOMBRES_EMPRESAS_BASE,
    calcular_plan_heatmap_1d,
    evaluar_salud_negocio_4d,
    obtener_proximo_earnings_nyse,
)
import engine.risk_budget as risk_mod
from engine.signals_1d import calcular_indicadores_1d, escanear_swingfolio
from engine.swingfolio import (
    descargar_velas_1d,
    obtener_mapa_sectores,
    obtener_tickers_base,
)
from engine.timemachine import ejecutar_time_machine_1d

STATE_FILE = ROOT_DIR / "scripts" / "estado_radar_heatmap.json"
TZ_NY = ZoneInfo("America/New_York")

RIESGO_PCT_DEFAULT = 0.30
MAX_POSICIONES_DEFAULT = 6
MAX_POR_SECTOR_DEFAULT = 2
HORIZONTE_SWING_SESIONES = 20
DIST_PUERTA_HEATMAP_PCT = 2.50


def cargar_estado_radar() -> Dict[str, Dict[str, Any]]:
    if not STATE_FILE.exists():
        return {}
    try:
        raw = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        hist = raw.get("historial", {})
        return hist if isinstance(hist, dict) else {}
    except Exception:
        return {}


def guardar_estado_radar(historial: Dict[str, Dict[str, Any]], hoy_iso: str) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    limpio: Dict[str, Dict[str, Any]] = {}
    hoy_d = pd.Timestamp(hoy_iso).date()
    for k, v in historial.items():
        if not isinstance(v, dict):
            continue
        try:
            f_d = pd.Timestamp(str(v.get("fecha_vela", hoy_iso))).date()
            if (hoy_d - f_d).days <= 30:
                limpio[k] = v
        except Exception:
            continue

    payload = {
        "updated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "historial": limpio,
    }
    STATE_FILE.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def debe_notificar_candidata(
    historial: Dict[str, Dict[str, Any]],
    ticker: str,
    bloque: str,
    fecha_vela_iso: str,
    entrada_plan: float,
    modo_prueba: bool,
) -> bool:
    """Evita correos repetidos de la misma zona HeatMap durante sesiones consecutivas."""
    if modo_prueba:
        return True

    clave = f"{ticker}:{bloque}"
    prev = historial.get(clave)
    if not prev:
        return True

    try:
        f_actual = pd.Timestamp(fecha_vela_iso).date()
        f_prev = pd.Timestamp(str(prev.get("fecha_vela", ""))).date()
        dias_diff = (f_actual - f_prev).days
    except Exception:
        return True

    if bloque == "ACTIVA":
        return dias_diff >= 2

    px_prev = float(prev.get("entrada", 0.0) or 0.0)
    cambio_nivel_pct = (abs(entrada_plan - px_prev) / px_prev * 100.0) if px_prev > 0 else 99.0
    return (dias_diff >= 4) or (cambio_nivel_pct >= 2.5)


def evaluar_clima_spy_y_sectores(datos_1d: Dict[str, pd.DataFrame]) -> Tuple[Dict[str, Any], Dict[str, Dict[str, Any]]]:
    """Calcula el régimen de SPY y la fuerza relativa 20d / clima de los 9 ETFs sectoriales."""
    spy_info: Dict[str, Any] = {
        "precio": 0.0,
        "var_1d": 0.0,
        "ret_20d": 0.0,
        "regimen": "DATOS N/D",
        "color": "#94A3B8",
    }
    sectores_etf: Dict[str, Dict[str, Any]] = {}

    df_spy = datos_1d.get("SPY")
    if df_spy is None or df_spy.empty or len(df_spy) < 55:
        return spy_info, sectores_etf

    ind_spy = calcular_indicadores_1d(df_spy)
    c_spy = float(ind_spy["Close"].iloc[-1])
    c_spy_prev = float(ind_spy["Close"].iloc[-2])
    c_spy_20 = float(ind_spy["Close"].iloc[-21]) if len(ind_spy) >= 21 else c_spy
    var_spy = ((c_spy - c_spy_prev) / c_spy_prev * 100.0) if c_spy_prev > 0 else 0.0
    ret20_spy = ((c_spy - c_spy_20) / c_spy_20 * 100.0) if c_spy_20 > 0 else 0.0
    e21_spy = float(ind_spy["EMA_21"].iloc[-1])
    e50_spy = float(ind_spy["EMA_50"].iloc[-1])

    if c_spy > e21_spy and c_spy > e50_spy:
        reg_spy, col_spy = "VIENTO A FAVOR", "#34D399"
    elif c_spy < e21_spy and c_spy < e50_spy:
        reg_spy, col_spy = "CAUTELA / BAJISTA", "#F87171"
    else:
        reg_spy, col_spy = "RÉGIMEN MIXTO", "#FBBF24"

    spy_info = {
        "precio": round(c_spy, 2),
        "var_1d": round(var_spy, 2),
        "ret_20d": round(ret20_spy, 2),
        "regimen": reg_spy,
        "color": col_spy,
    }

    for etf in sorted(set(MAPA_SECTOR_A_ETF.values())):
        df_e = datos_1d.get(etf)
        if df_e is None or df_e.empty or len(df_e) < 55:
            continue
        ind_e = calcular_indicadores_1d(df_e)
        ce = float(ind_e["Close"].iloc[-1])
        ce20 = float(ind_e["Close"].iloc[-21]) if len(ind_e) >= 21 else ce
        ret20_e = ((ce - ce20) / ce20 * 100.0) if ce20 > 0 else 0.0
        rs_20 = round(ret20_e - ret20_spy, 2)
        ze = float(ind_e["Z_SCORE"].iloc[-1]) if pd.notna(ind_e["Z_SCORE"].iloc[-1]) else 0.0
        sobre_emas = bool(ind_e["SOBRE_3_EMAS"].iloc[-1])
        e50_e = float(ind_e["EMA_50"].iloc[-1])

        if sobre_emas and rs_20 >= 0.0:
            clima, col = "VIENTO A FAVOR", "#34D399"
        elif ze <= -1.20:
            clima, col = "ZONA DE GIRO", "#38BDF8"
        elif (ce < e50_e) and (rs_20 <= -2.0):
            clima, col = "PRESIÓN BAJISTA", "#F87171"
        else:
            clima, col = "NEUTRO / MIXTO", "#FBBF24"

        sectores_etf[etf] = {
            "clima": clima,
            "rs_20d": rs_20,
            "z_score": round(ze, 2),
            "color": col,
        }

    return spy_info, sectores_etf


def _pildora_html(texto: str, fg: str, bg: str, border: str) -> str:
    return (
        f'<span style="display:inline-block;padding:2px 8px;border-radius:999px;'
        f'font-size:10.5px;font-weight:700;letter-spacing:0.04em;color:{fg};'
        f'background:{bg};border:1px solid {border};white-space:nowrap;">'
        f"{html.escape(texto)}</span>"
    )


def _render_tarjeta_candidata_html(item: Dict[str, Any]) -> str:
    es_activa = item["bloque"] == "ACTIVA"
    borde_izq = "#10B981" if es_activa else "#F59E0B"
    pill_tipo = (
        _pildora_html(item["subtipo_corto"], "#6EE7B7", "rgba(16,185,129,0.16)", "rgba(52,211,153,0.40)")
        if es_activa
        else _pildora_html(item["subtipo_corto"], "#FDE68A", "rgba(245,158,11,0.16)", "rgba(251,191,36,0.42)")
    )
    pill_salud = _pildora_html(
        f"4D: {item['salud_etiqueta']}",
        "#6EE7B7" if item["salud_ok_pleno"] else "#FDE68A",
        "rgba(16,185,129,0.14)" if item["salud_ok_pleno"] else "rgba(245,158,11,0.14)",
        "rgba(52,211,153,0.35)" if item["salud_ok_pleno"] else "rgba(251,191,36,0.35)",
    )
    pill_portero = (
        _pildora_html("PASS", "#6EE7B7", "rgba(16,185,129,0.16)", "rgba(52,211,153,0.40)")
        if not item["alertas_portero"]
        else _pildora_html("PASS CON ALERTAS", "#FDE68A", "rgba(245,158,11,0.15)", "rgba(251,191,36,0.40)")
    )

    nota_warn_html = ""
    if item["nota_alerta"]:
        nota_warn_html = (
            f'<div style="margin-top:8px;padding:6px 10px;border-radius:6px;'
            f'background:#191612;border:1px solid #4B3919;font-size:11.5px;color:#FDE68A;">'
            f"&#9888; {html.escape(item['nota_alerta'])}</div>"
        )

    return (
        f'<div style="background:#151D2C;border:1px solid #263248;border-left:4px solid {borde_izq};'
        f'border-radius:10px;padding:13px 15px;margin-bottom:11px;">'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;">'
        f"<tr>"
        f'<td style="vertical-align:top;padding-bottom:8px;">'
        f'<span style="font-family:Consolas,Monaco,monospace;font-size:17px;font-weight:800;color:#F0F6FC;">'
        f"{html.escape(item['ticker'])}</span> "
        f'<span style="font-size:13px;color:#94A3B8;">{html.escape(item["empresa"])} &middot; {html.escape(item["sector"])}</span>'
        f'<div style="margin-top:4px;font-size:11.5px;color:{item["etf_color"]};font-weight:600;">'
        f'{html.escape(item["etf_resumen"])}</div>'
        f"</td>"
        f'<td align="right" style="vertical-align:top;padding-bottom:8px;">'
        f"{pill_tipo} {pill_salud} {pill_portero}"
        f"</td>"
        f"</tr>"
        f"</table>"
        f'<div style="height:6px;border-radius:999px;overflow:hidden;background:#1E2638;margin:2px 0 9px 0;">'
        f'<div style="width:33.3%;height:6px;background:#EF4444;float:left;"></div>'
        f'<div style="width:66.7%;height:6px;background:#10B981;float:left;"></div>'
        f"</div>"
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        f'style="border-collapse:collapse;font-family:Consolas,Monaco,monospace;font-size:12px;background:#0F1521;border:1px solid #1F2A3D;border-radius:8px;">'
        f"<tr>"
        f'<td style="padding:8px 10px;border-right:1px solid #1F2A3D;">'
        f'<div style="font-size:10px;color:#8B949E;font-family:Arial,sans-serif;">CIERRE HOY</div>'
        f'<div style="color:#E6EDF3;font-weight:700;margin-top:2px;">${item["cierre_hoy"]:,.2f} ({item["var_1d"]:+.2f}%)</div>'
        f"</td>"
        f'<td style="padding:8px 10px;border-right:1px solid #1F2A3D;">'
        f'<div style="font-size:10px;color:#8B949E;font-family:Arial,sans-serif;">ENTRADA LIMIT ({item["qty"]} ACC.)</div>'
        f'<div style="color:#93C5FD;font-weight:700;margin-top:2px;">${item["entrada"]:,.2f} ({item["dist_cierre_pct"]:+.2f}%)</div>'
        f"</td>"
        f'<td style="padding:8px 10px;border-right:1px solid #1F2A3D;">'
        f'<div style="font-size:10px;color:#8B949E;font-family:Arial,sans-serif;">STOP LOSS (-1R)</div>'
        f'<div style="color:#FCA5A5;font-weight:700;margin-top:2px;">${item["stop"]:,.2f} (-${item["riesgo_usd"]:,.2f})</div>'
        f"</td>"
        f'<td style="padding:8px 10px;">'
        f'<div style="font-size:10px;color:#8B949E;font-family:Arial,sans-serif;">TP1 (+2.0R)</div>'
        f'<div style="color:#6EE7B7;font-weight:700;margin-top:2px;">${item["tp1"]:,.2f} (+${item["ganancia_usd"]:,.2f})</div>'
        f"</td>"
        f"</tr>"
        f"</table>"
        f'<div style="margin-top:8px;font-size:11.5px;color:#B6C0CE;line-height:1.5;">'
        f'<b style="color:#E6EDF3;">Monte Carlo:</b> <span style="font-family:Consolas,monospace;color:#6EE7B7;">{item["mc_esp_r"]:+.3f}R</span> '
        f'(TP {item["mc_tp_pct"]:.1f}% &middot; WR {item["mc_wr_pct"]:.1f}%) &nbsp;|&nbsp; '
        f'<b style="color:#E6EDF3;">Backtest 2A:</b> <span style="font-family:Consolas,monospace;color:#93C5FD;">{item["bt_esp_r"]:+.3f}R</span> '
        f'({item["bt_tp"]} TP / {item["bt_sl"]} SL) &nbsp;|&nbsp; '
        f'<b style="color:#E6EDF3;">1.&ordf; Zona Verde:</b> <span style="font-family:Consolas,monospace;color:#34D399;">${item["obj_verde"]:,.2f} (+{item["rec_verde_r"]:.2f}R)</span>'
        f'<br><b style="color:#E6EDF3;">Negocio 4D:</b> {html.escape(item["salud_resumen"])} &nbsp;|&nbsp; '
        f'<b style="color:#E6EDF3;">Earnings:</b> {html.escape(item["earnings_txt"])}'
        f"</div>"
        f"{nota_warn_html}"
        f"</div>"
    )


def construir_correo_radar_dark(
    cuenta: Dict[str, Any],
    activos_en_curso: List[str],
    sectores_tope: List[str],
    fecha_vela: str,
    hora_ny_txt: str,
    spy_info: Dict[str, Any],
    activas: List[Dict[str, Any]],
    heatmap_hits: List[Dict[str, Any]],
    cercanas_ref: List[Dict[str, Any]],
    modo_prueba: bool,
) -> Tuple[str, str, str]:
    """Devuelve (asunto, texto_plano, html_dark_terminal)."""
    n_act = len(activas)
    n_hm = len(heatmap_hits)
    pref_test = "[PRUEBA] " if modo_prueba else ""

    tks_resumen = [x["ticker"] for x in (activas + heatmap_hits)]
    tks_str = ", ".join(tks_resumen[:5]) + ("..." if len(tks_resumen) > 5 else "")

    if n_act > 0 and n_hm > 0:
        asunto = f"{pref_test}[InverSync] RADAR 1D + HEATMAP: {n_act} Señal(es) y {n_hm} en Zona ({tks_str})"
    elif n_act > 0:
        asunto = f"{pref_test}[InverSync] SEÑAL 1D ACTIVA AL CIERRE: {tks_str}"
    elif n_hm > 0:
        asunto = f"{pref_test}[InverSync] POSIBLE COMPRA HEATMAP: {tks_str} en Zona de Espera"
    else:
        asunto = f"{pref_test}[InverSync] Diagnóstico Radar 1D + HeatMap ({fecha_vela} · Sin alertas nuevas)"

    equity = float(cuenta.get("equity", 0.0))
    cash = float(cuenta.get("cash", 0.0))
    riesgo_1r = float(cuenta.get("riesgo_030_usd", round(equity * 0.003, 2)))
    acc_id = str(cuenta.get("id", "PAPER"))
    cupo_txt = f"{len(activos_en_curso)}/{MAX_POSICIONES_DEFAULT}"
    en_curso_txt = ", ".join(activos_en_curso) if activos_en_curso else "Ninguno"
    tope_sec_txt = ", ".join(sectores_tope) if sectores_tope else "Ninguno al tope (2/2)"

    lineas_txt = [
        f"InverSync Swing Engine — Radar 1D + Zonas HeatMap ({fecha_vela})",
        f"Cuenta Paper #{acc_id} | Equity: ${equity:,.2f} | Efectivo: ${cash:,.2f} | 1R (0.30%): ${riesgo_1r:,.2f}",
        f"Cupos activos ({cupo_txt}): {en_curso_txt} | Sectores en tope 2/2: {tope_sec_txt}",
        f"Clima S&P 500 (SPY): {spy_info['regimen']} (${spy_info['precio']:,.2f}, 1D {spy_info['var_1d']:+.2f}%, 20d {spy_info['ret_20d']:+.2f}%)",
        "",
    ]
    for titulo_b, lista_b in [
        ("1. SEÑALES 1D CONFIRMADAS AL CIERRE", activas),
        ("2. TOQUE / CERCANÍA A ZONA HEATMAP (POSIBLE ENTRADA)", heatmap_hits),
    ]:
        lineas_txt.append(titulo_b)
        if not lista_b:
            lineas_txt.append("  - Sin candidatas nuevas que superen todos los filtros hoy.")
        for it in lista_b:
            lineas_txt.append(
                f"  - {it['ticker']} ({it['empresa']}): {it['subtipo_corto']} | "
                f"{it['qty']} acc. Limit @ ${it['entrada']:,.2f} | SL ${it['stop']:,.2f} (-${it['riesgo_usd']:,.2f}) | "
                f"TP1 ${it['tp1']:,.2f} (+${it['ganancia_usd']:,.2f}) | MC {it['mc_esp_r']:+.3f}R | BT {it['bt_esp_r']:+.3f}R | 4D {it['salud_etiqueta']}"
            )
        lineas_txt.append("")
    lineas_txt.append("Nota: Escenario cuantitativo en Paper Mode. Verifica el gráfico 1D en InverSync antes de enviar órdenes.")
    texto_plano = "\n".join(lineas_txt)

    sec_activas_html = ""
    if activas:
        sec_activas_html = (
            '<div style="margin-top:16px;">'
            '<div style="font-size:12px;font-weight:800;letter-spacing:0.06em;text-transform:uppercase;color:#34D399;margin-bottom:8px;">'
            f"&#9679; Bloque 1 &middot; Señales 1D Confirmadas al Cierre ({n_act})</div>"
            + "".join(_render_tarjeta_candidata_html(x) for x in activas)
            + "</div>"
        )

    sec_hm_html = ""
    if heatmap_hits:
        sec_hm_html = (
            '<div style="margin-top:16px;">'
            '<div style="font-size:12px;font-weight:800;letter-spacing:0.06em;text-transform:uppercase;color:#FBBF24;margin-bottom:8px;">'
            f"&#9679; Bloque 2 &middot; En Zona HeatMap / Posible Entrada ({n_hm})</div>"
            + "".join(_render_tarjeta_candidata_html(x) for x in heatmap_hits)
            + "</div>"
        )

    sec_vacia_html = ""
    if not activas and not heatmap_hits:
        filas_ref = ""
        for r in cercanas_ref[:4]:
            filas_ref += (
                f'<tr style="border-top:1px solid #1F2A3D;">'
                f'<td style="padding:6px 8px;color:#F0F6FC;font-weight:700;">{html.escape(r["ticker"])}</td>'
                f'<td style="padding:6px 8px;color:#94A3B8;">{html.escape(r["estado"])}</td>'
                f'<td style="padding:6px 8px;color:#E6EDF3;" align="right">${r["cierre"]:,.2f}</td>'
                f'<td style="padding:6px 8px;color:#FDE68A;" align="right">${r["pos_ent"]:,.2f}</td>'
                f'<td style="padding:6px 8px;color:#93C5FD;" align="right">{r["dist_pct"]:+.2f}%</td>'
                f"</tr>"
            )
        tabla_ref = (
            '<div style="margin-top:10px;font-size:11.5px;color:#94A3B8;">Activos con cupo libre más próximos a su Posible Entrada HeatMap:</div>'
            '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            'style="margin-top:6px;border-collapse:collapse;font-family:Consolas,Monaco,monospace;font-size:11.5px;background:#0E1420;border:1px solid #1F2A3D;border-radius:7px;">'
            '<tr style="color:#8B949E;font-family:Arial,sans-serif;font-size:10.5px;">'
            '<th align="left" style="padding:6px 8px;">TICKER</th>'
            '<th align="left" style="padding:6px 8px;">ESTADO 1D</th>'
            '<th align="right" style="padding:6px 8px;">CIERRE</th>'
            '<th align="right" style="padding:6px 8px;">POS. ENTRADA</th>'
            '<th align="right" style="padding:6px 8px;">DISTANCIA</th>'
            f"</tr>{filas_ref}</table>"
            if filas_ref
            else ""
        )
        sec_vacia_html = (
            '<div style="margin-top:16px;background:#141C2B;border:1px solid #253248;border-radius:10px;padding:14px;">'
            '<div style="font-size:13px;font-weight:700;color:#E6EDF3;">Sin alertas nuevas que superen todos los filtros hoy</div>'
            '<div style="font-size:12px;color:#94A3B8;margin-top:4px;">'
            "En ejecución diaria programada este escenario termina en silencio para no generar ruido en tu bandeja. "
            "Se envía ahora porque activaste el modo de prueba manual."
            f"</div>{tabla_ref}</div>"
        )

    pill_header = _pildora_html(
        "MODO PRUEBA" if modo_prueba else "CIERRE 1D NY",
        "#7DD3FC" if modo_prueba else "#6EE7B7",
        "rgba(56,189,248,0.15)" if modo_prueba else "rgba(16,185,129,0.15)",
        "rgba(56,189,248,0.40)" if modo_prueba else "rgba(52,211,153,0.40)",
    )
    pill_spy = _pildora_html(spy_info["regimen"], spy_info["color"], "#162032", "#2B3B55")

    html_body = f"""<!DOCTYPE html>
<html>
<body style="margin:0;padding:0;background-color:#0B0F17;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Arial,sans-serif;color:#E6EDF3;">
  <div style="max-width:680px;margin:0 auto;padding:18px 12px;">
    <div style="background-color:#111723;border:1px solid #232D3F;border-radius:14px;padding:18px 20px;">
      <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;border-bottom:1px solid #1E2738;padding-bottom:12px;">
        <tr>
          <td>
            <div style="font-size:11px;letter-spacing:0.08em;text-transform:uppercase;color:#26A69A;font-weight:800;">InverSync Swing Engine</div>
            <div style="font-size:18px;font-weight:800;color:#F0F6FC;margin-top:2px;">Radar 1D &amp; Vigilante Zonas HeatMap</div>
            <div style="font-size:11.5px;color:#8B949E;margin-top:2px;">Vela 1D: <b style="color:#CBD5E1;">{html.escape(fecha_vela)}</b> &middot; Evaluado: {html.escape(hora_ny_txt)}</div>
          </td>
          <td align="right" style="vertical-align:top;">
            {_pildora_html(f"PAPER #{acc_id}", "#CBD5E1", "#182234", "#2A3954")}<br>
            <div style="margin-top:6px;">{pill_header}</div>
          </td>
        </tr>
      </table>

      <div style="margin-top:12px;background:#0E1420;border:1px solid #1F293D;border-radius:9px;padding:9px 12px;font-size:12px;color:#CBD5E1;">
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
          <tr>
            <td><b>Clima Mercado (SPY):</b> ${spy_info['precio']:,.2f} ({spy_info['var_1d']:+.2f}% 1D &middot; {spy_info['ret_20d']:+.2f}% 20d)</td>
            <td align="right">{pill_spy}</td>
          </tr>
        </table>
      </div>

      <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin-top:10px;border-collapse:separate;border-spacing:6px 0;">
        <tr>
          <td width="25%" style="background:#0E1420;border:1px solid #1F293D;border-radius:8px;padding:8px 10px;">
            <div style="font-size:10px;color:#8B949E;text-transform:uppercase;">Capital (Equity)</div>
            <div style="font-family:Consolas,monospace;font-size:13.5px;font-weight:700;color:#F0F6FC;margin-top:2px;">${equity:,.2f}</div>
          </td>
          <td width="25%" style="background:#0E1420;border:1px solid #1F293D;border-radius:8px;padding:8px 10px;">
            <div style="font-size:10px;color:#8B949E;text-transform:uppercase;">Presupuesto 1R</div>
            <div style="font-family:Consolas,monospace;font-size:13.5px;font-weight:700;color:#26A69A;margin-top:2px;">${riesgo_1r:,.2f}</div>
          </td>
          <td width="25%" style="background:#0E1420;border:1px solid #1F293D;border-radius:8px;padding:8px 10px;">
            <div style="font-size:10px;color:#8B949E;text-transform:uppercase;">Cupo Activo</div>
            <div style="font-family:Consolas,monospace;font-size:13.5px;font-weight:700;color:#93C5FD;margin-top:2px;">{html.escape(cupo_txt)}</div>
          </td>
          <td width="25%" style="background:#0E1420;border:1px solid #1F293D;border-radius:8px;padding:8px 10px;">
            <div style="font-size:10px;color:#8B949E;text-transform:uppercase;">Efectivo Libre</div>
            <div style="font-family:Consolas,monospace;font-size:13.5px;font-weight:700;color:#E6EDF3;margin-top:2px;">${cash:,.2f}</div>
          </td>
        </tr>
      </table>

      <div style="margin-top:8px;font-size:11.5px;color:#8B949E;">
        <b style="color:#CBD5E1;">En curso / cola:</b> {html.escape(en_curso_txt)} &nbsp;&middot;&nbsp;
        <b style="color:#CBD5E1;">Sectores 2/2:</b> {html.escape(tope_sec_txt)}
      </div>

      {sec_activas_html}
      {sec_hm_html}
      {sec_vacia_html}

      <div style="margin-top:16px;padding-top:11px;border-top:1px solid #1E2738;font-size:11px;color:#6E7681;line-height:1.45;">
        Filtro aplicado: Cupo libre (&lt;6 global, &lt;2 sector) &middot; Tamaño &ge;1 acc. dentro de 1R (0.30%) &middot;
        Monte Carlo y Backtest 2A positivos &middot; Sin Earnings &le;5 ses. NYSE &middot; Salud del Negocio &ge;3/4.<br>
        Este reporte automático no envía órdenes por sí solo; valida la estructura en <b>02 &middot; Análisis y Ejecución</b> antes de confirmar en Alpaca Paper.
      </div>
    </div>
  </div>
</body>
</html>"""
    return asunto, texto_plano, html_body


def enviar_correo_html(
    sender: str,
    app_password: str,
    receiver: str,
    asunto: str,
    texto_plano: str,
    html_body: str,
) -> None:
    msg = EmailMessage()
    msg["From"] = formataddr(("InverSync Swing Engine", sender))
    msg["To"] = receiver
    msg["Subject"] = asunto
    msg.set_content(texto_plano)
    msg.add_alternative(html_body, subtype="html")

    contexto = ssl.create_default_context()
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=contexto, timeout=25) as smtp:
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
        nom
        for nom, val in [
            ("ALPACA_API_KEY", api_key),
            ("ALPACA_SECRET_KEY", secret_key),
            ("EMAIL_SENDER", email_sender),
            ("EMAIL_APP_PASSWORD", email_pass),
        ]
        if not val
    ]
    if faltantes:
        raise RuntimeError(f"Faltan secretos en GitHub Actions: {', '.join(faltantes)}")

    ahora_ny = datetime.now(TZ_NY)
    hoy_ny = ahora_ny.date()
    hora_ny_txt = ahora_ny.strftime("%Y-%m-%d %I:%M %p (NY)")

    broker = AlpacaPaperBroker(api_key=api_key, secret_key=secret_key, paper_only=True)
    cuenta = broker.obtener_cuenta()
    posiciones = broker.obtener_posiciones()
    ordenes_abiertas = broker.obtener_ordenes_abiertas()

    mapa_sectores = obtener_mapa_sectores()
    tickers_base = obtener_tickers_base()

    simbolos_pos = {str(p.get("symbol", "")).upper() for p in posiciones if p.get("symbol")}
    simbolos_ord = {str(o.get("symbol", "")).upper() for o in ordenes_abiertas if o.get("symbol")}
    activos_en_curso = sorted(simbolos_pos | simbolos_ord)

    ocupacion_sector: Dict[str, int] = {}
    for s_act in activos_en_curso:
        sec_act = mapa_sectores.get(s_act, "")
        if sec_act:
            ocupacion_sector[sec_act] = ocupacion_sector.get(sec_act, 0) + 1

    sectores_tope = sorted([s for s, n in ocupacion_sector.items() if n >= MAX_POR_SECTOR_DEFAULT])

    simbolos_lote = sorted(set(tickers_base) | {"SPY"} | set(MAPA_SECTOR_A_ETF.values()))
    datos_1d, _ = descargar_velas_1d(simbolos_lote, periodo="2y")
    df_spy = datos_1d.get("SPY")
    if df_spy is None or df_spy.empty:
        raise RuntimeError("No se pudieron descargar velas 1D de referencia (SPY).")

    fecha_vela_spy = pd.Timestamp(df_spy.index[-1]).date()
    fecha_vela_iso = fecha_vela_spy.strftime("%Y-%m-%d")

    if (not modo_prueba) and (fecha_vela_spy != hoy_ny):
        print(
            f"Sin sesión bursátil nueva hoy ({hoy_ny}; última vela SPY: {fecha_vela_iso}). "
            "Feriado o mercado sin cierre nuevo. Fin en silencio."
        )
        return

    if (not modo_prueba) and (len(activos_en_curso) >= MAX_POSICIONES_DEFAULT):
        print(f"Cupo global lleno ({len(activos_en_curso)}/{MAX_POSICIONES_DEFAULT}). Fin en silencio.")
        return

    spy_info, sectores_etf = evaluar_clima_spy_y_sectores(datos_1d)
    datos_acciones = {tk: datos_1d[tk] for tk in tickers_base if tk in datos_1d}
    df_radar = escanear_swingfolio(datos_acciones, mapa_sectores)
    if df_radar.empty:
        print("Escáner 1D vacío. Fin.")
        return

    historial_notif = cargar_estado_radar()
    sig_params = inspect.signature(risk_mod.evaluar_orden_swing).parameters
    soporta_earnings = "earnings_info" in sig_params and "horizonte_dias" in sig_params
    fn_sesiones = getattr(risk_mod, "contar_sesiones_nyse", None)

    equity = float(cuenta.get("equity", 0.0))
    cash = float(cuenta.get("cash", 0.0))
    riesgo_max_usd = round(equity * (RIESGO_PCT_DEFAULT / 100.0), 2)

    activas_aprobadas: List[Dict[str, Any]] = []
    heatmap_aprobadas: List[Dict[str, Any]] = []
    cercanas_ref: List[Dict[str, Any]] = []

    for _, fila in df_radar.iterrows():
        tk = str(fila["Ticker"]).upper()
        sector = str(fila["Sector"])
        pri = int(fila["Prioridad"])
        cierre_hoy = float(fila["Cierre ($)"])
        var_1d = float(fila["Var 1D (%)"])
        stop_sug = float(fila["Stop Sugerido ($)"])

        if tk in activos_en_curso:
            continue
        if len(activos_en_curso) >= MAX_POSICIONES_DEFAULT:
            continue
        if ocupacion_sector.get(sector, 0) >= MAX_POR_SECTOR_DEFAULT:
            continue

        df_tk = datos_acciones.get(tk)
        if df_tk is None or df_tk.empty:
            continue

        plan_hm = calcular_plan_heatmap_1d(
            df_1d=df_tk,
            precio_ref=cierre_hoy,
            prioridad=pri,
            stop_actual=stop_sug,
        )
        if not plan_hm.get("disponible"):
            continue

        low_hoy = float(df_tk["Low"].iloc[-1])
        bloque: Optional[str] = None
        subtipo_corto = ""

        if pri <= 3:
            bloque = "ACTIVA"
            ent_eval = round(cierre_hoy, 2)
            sl_eval = round(stop_sug, 2)
            tp1_eval = round(ent_eval + 2.0 * max(0.05, ent_eval - sl_eval), 2)
            subtipo_corto = (
                "SEÑAL DOBLE 1D"
                if pri == 1
                else ("CRUCE 3 EMAs" if pri == 2 else "GIRO ZONA ROJA")
            )
        else:
            ent_hm = float(plan_hm["entrada_plan"])
            z_alta = float(plan_hm["zona_alta"])
            sl_hm = float(plan_hm["stop_plan"])
            tp1_hm = float(plan_hm["tp1_plan_2r"])
            dist_hm_pct = float(plan_hm["dist_entrada_pct"])

            cercanas_ref.append(
                {
                    "ticker": tk,
                    "estado": "EN VIGILANCIA" if pri == 4 else ("EN TENDENCIA" if pri == 6 else ("EXTENDIDA" if pri == 5 else "NEUTRO")),
                    "cierre": cierre_hoy,
                    "pos_ent": ent_hm,
                    "dist_pct": dist_hm_pct,
                }
            )

            if cierre_hoy <= sl_hm * 1.002:
                continue

            toco_franja = (low_hoy <= max(z_alta, ent_hm * 1.003)) and (cierre_hoy <= z_alta * 1.018)
            en_puerta = (-DIST_PUERTA_HEATMAP_PCT <= dist_hm_pct <= 0.35)

            if toco_franja or en_puerta:
                bloque = "HEATMAP"
                ent_eval = round(ent_hm, 2)
                sl_eval = round(sl_hm, 2)
                tp1_eval = round(tp1_hm, 2)
                subtipo_corto = "TOQUE ZONA HEATMAP" if toco_franja else f"A {dist_hm_pct:+.2f}% DE ZONA"

        if bloque is None:
            continue

        riesgo_u = round(ent_eval - sl_eval, 2)
        if riesgo_u < 0.05 or ent_eval <= 0:
            continue
        qty_prelim = min(
            math.floor(riesgo_max_usd / riesgo_u),
            math.floor(cash / ent_eval),
            math.floor((equity * 0.25) / ent_eval),
        )
        if qty_prelim < 1:
            continue

        if not debe_notificar_candidata(historial_notif, tk, bloque, fecha_vela_iso, ent_eval, modo_prueba):
            continue

        try:
            tm_res = ejecutar_time_machine_1d(
                df_1d=df_tk,
                entry_price=ent_eval,
                stop_price=sl_eval,
                tp_price=tp1_eval,
                modo_senial="AMBOS",
                horizonte_dias=HORIZONTE_SWING_SESIONES,
            )
        except Exception:
            continue

        earn_info = obtener_proximo_earnings_nyse(
            ticker=tk,
            hoy_ny=fecha_vela_spy,
            horizonte_dias=HORIZONTE_SWING_SESIONES,
            fn_contar_sesiones=fn_sesiones,
        )

        kwargs_ext: Dict[str, Any] = {}
        if soporta_earnings:
            kwargs_ext["earnings_info"] = earn_info
            kwargs_ext["horizonte_dias"] = HORIZONTE_SWING_SESIONES

        eval_r = risk_mod.evaluar_orden_swing(
            ticker=tk,
            sector=sector,
            entry_price=ent_eval,
            stop_price=sl_eval,
            tp_price=tp1_eval,
            cuenta=cuenta,
            posiciones_abiertas=posiciones,
            ordenes_abiertas=ordenes_abiertas,
            mapa_sectores=mapa_sectores,
            riesgo_pct=RIESGO_PCT_DEFAULT,
            tm_resultado=tm_res,
            df_1d=df_tk,
            mercado_abierto=False,
            max_posiciones=MAX_POSICIONES_DEFAULT,
            max_por_sector=MAX_POR_SECTOR_DEFAULT,
            ratio_minimo=1.95,
            **kwargs_ext,
        )
        if not eval_r.get("aprobada", False):
            continue

        if earn_info.get("disponible") and int(earn_info.get("sesiones_habiles", 99)) <= 5:
            continue

        salud = evaluar_salud_negocio_4d(tk, precio_ref=cierre_hoy)
        if salud.get("disponible") and (not salud.get("es_etf")) and int(salud.get("score", 0)) < 3:
            continue

        bol = eval_r["boleta"]
        bt = tm_res.get("backtest_real", {})
        etf_tk = MAPA_SECTOR_A_ETF.get(sector, "SPY")
        etf_ctx = sectores_etf.get(etf_tk, {"clima": "MIXTO", "rs_20d": 0.0, "color": "#94A3B8"})

        alertas_limpias = [
            str(a)
            for a in eval_r.get("alertas", [])
            if "Mercado NY cerrado" not in str(a)
        ]
        if bloque == "HEATMAP":
            alertas_limpias.append("Zona proyectada sin vela 1D de giro aún: vigilar reacción o evaluar Buy Limit.")

        if earn_info.get("disponible"):
            earnings_txt = f"{earn_info['fecha_corta']} ({earn_info['sesiones_habiles']} ses. NYSE)"
        else:
            earnings_txt = "Sin fecha confirmada"

        item_cand = {
            "ticker": tk,
            "empresa": NOMBRES_EMPRESAS_BASE.get(tk, tk),
            "sector": sector,
            "bloque": bloque,
            "subtipo_corto": subtipo_corto,
            "etf_resumen": f"{etf_tk} · {etf_ctx['clima']} (RS 20d {etf_ctx['rs_20d']:+.2f}pp)",
            "etf_color": etf_ctx["color"],
            "rs_20d": float(etf_ctx["rs_20d"]),
            "cierre_hoy": cierre_hoy,
            "var_1d": var_1d,
            "entrada": float(bol["entry_price"]),
            "dist_cierre_pct": round(((float(bol["entry_price"]) - cierre_hoy) / cierre_hoy) * 100.0, 2),
            "stop": float(bol["stop_price"]),
            "tp1": float(bol["tp_price"]),
            "qty": int(bol["qty_entera"]),
            "riesgo_usd": float(bol["perdida_planeada_usd"]),
            "ganancia_usd": float(bol["ganancia_objetivo_usd"]),
            "mc_esp_r": float(tm_res.get("esperanza_r", 0.0)),
            "mc_tp_pct": float(tm_res.get("pct_objetivo", 0.0)),
            "mc_wr_pct": float(tm_res.get("win_rate_resueltas_pct", 0.0)),
            "bt_esp_r": float(bt.get("esperanza_r", 0.0)),
            "bt_tp": int(bt.get("objetivo", 0)),
            "bt_sl": int(bt.get("stop", 0)),
            "obj_verde": float(plan_hm.get("objetivo_verde", bol["tp_price"])),
            "rec_verde_r": float(plan_hm.get("recorrido_verde_r", 2.0)),
            "salud_etiqueta": str(salud.get("etiqueta", "POR VERIFICAR")),
            "salud_ok_pleno": bool(salud.get("disponible") and int(salud.get("score", 0)) >= 3),
            "salud_resumen": str(salud.get("resumen_corto", "Verificar fundamentales")),
            "earnings_txt": earnings_txt,
            "alertas_portero": alertas_limpias,
            "nota_alerta": " · ".join(alertas_limpias[:2]) if alertas_limpias else "",
        }

        if bloque == "ACTIVA":
            activas_aprobadas.append(item_cand)
        else:
            heatmap_aprobadas.append(item_cand)

    activas_aprobadas.sort(key=lambda x: (x["rs_20d"], x["mc_esp_r"]), reverse=True)
    heatmap_aprobadas.sort(key=lambda x: (abs(x["dist_cierre_pct"]), -x["mc_esp_r"]))
    cercanas_ref.sort(key=lambda x: abs(x["dist_pct"]))

    if (not modo_prueba) and (not activas_aprobadas) and (not heatmap_aprobadas):
        print("Sin candidatas nuevas que superen todos los filtros hoy. Fin en silencio.")
        return

    asunto, texto_plano, html_body = construir_correo_radar_dark(
        cuenta=cuenta,
        activos_en_curso=activos_en_curso,
        sectores_tope=sectores_tope,
        fecha_vela=fecha_vela_iso,
        hora_ny_txt=hora_ny_txt,
        spy_info=spy_info,
        activas=activas_aprobadas,
        heatmap_hits=heatmap_aprobadas,
        cercanas_ref=cercanas_ref,
        modo_prueba=modo_prueba,
    )

    enviar_correo_html(
        sender=email_sender,
        app_password=email_pass,
        receiver=email_receiver,
        asunto=asunto,
        texto_plano=texto_plano,
        html_body=html_body,
    )
    print(f"Correo enviado con éxito: {asunto}")

    if not modo_prueba:
        for it in activas_aprobadas + heatmap_aprobadas:
            clave = f"{it['ticker']}:{it['bloque']}"
            historial_notif[clave] = {
                "fecha_vela": fecha_vela_iso,
                "entrada": it["entrada"],
                "subtipo": it["subtipo_corto"],
            }
        guardar_estado_radar(historial_notif, hoy_iso=fecha_vela_iso)


if __name__ == "__main__":
    main()
