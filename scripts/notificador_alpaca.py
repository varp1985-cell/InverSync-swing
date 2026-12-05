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


def obtener_ordenes_recientes(api_key: str, secret_key: str, limit: int = 50) -> List[Dict[str, Any]]:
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
    # Conservar los últimos 500 IDs para mantener liviano el archivo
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
    return dt.astimezone(TZ_LOCAL).strftime("%Y-%m-%d %I:%M:%S %p (NY)")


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

        sl_px, tp_px = _extraer_sl_tp(ord_dict) if padre is None else (None, None)
        precio_entrada_padre = None
        if padre is not None and padre.get("filled_avg_price"):
            precio_entrada_padre = float(padre["filled_avg_price"])

        encontradas[oid] = {
            "id": oid,
            "symbol": str(ord_dict.get("symbol", "")).upper(),
            "side": str(ord_dict.get("side", "")).lower(),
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


def enviar_correo(
    sender: str,
    app_password: str,
    receiver: str,
    asunto: str,
    cuerpo: str,
) -> None:
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = receiver
    msg["Subject"] = asunto
    msg.set_content(cuerpo)

    contexto = ssl.create_default_context()
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=contexto, timeout=20) as smtp:
        smtp.login(sender, app_password)
        smtp.send_message(msg)


def construir_mensaje_ejecucion(ej: Dict[str, Any], cuenta: Dict[str, Any]) -> Tuple[str, str]:
    tk = ej["symbol"]
    qty = ej["qty"]
    qty_txt = str(int(qty)) if qty % 1 == 0 else f"{qty:.4f}"
    px = ej["price"]
    total = qty * px
    hora_txt = _formatear_hora_local(ej["dt_fill"])
    equity = float(cuenta.get("equity", 0.0))
    cash = float(cuenta.get("cash", 0.0))

    if ej["side"] == "buy":
        asunto = f"[InverSync] COMPRA EJECUTADA: {qty_txt} {tk} @ ${px:,.2f}"
        lineas = [
            f"Se ejecutó una orden de COMPRA en tu cuenta Paper de Alpaca.",
            "",
            f"Activo: {tk}",
            f"Cantidad: {qty_txt} acciones",
            f"Precio ejecutado: ${px:,.2f}",
            f"Monto total: ${total:,.2f}",
            f"Hora de ejecución: {hora_txt}",
        ]
        if ej["sl_px"] is not None or ej["tp_px"] is not None:
            sl_txt = f"${ej['sl_px']:,.2f}" if ej["sl_px"] else "N/A"
            tp_txt = f"${ej['tp_px']:,.2f}" if ej["tp_px"] else "N/A"
            lineas.append(f"Protecciones Bracket activadas: Stop Loss {sl_txt} | Take Profit {tp_txt}")
    else:
        tipo = ej["type"]
        if tipo == "limit":
            etiqueta = "TAKE PROFIT"
        elif tipo in ("stop", "stop_limit"):
            etiqueta = "STOP LOSS"
        else:
            etiqueta = "VENTA EJECUTADA"

        asunto = f"[InverSync] {etiqueta}: {qty_txt} {tk} @ ${px:,.2f}"
        lineas = [
            f"Se ejecutó una orden de SALIDA ({etiqueta}) en tu cuenta Paper de Alpaca.",
            "",
            f"Activo: {tk}",
            f"Cantidad: {qty_txt} acciones",
            f"Precio salida: ${px:,.2f}",
            f"Monto total: ${total:,.2f}",
            f"Hora de ejecución: {hora_txt}",
        ]
        if ej["precio_entrada_padre"]:
            entrada = ej["precio_entrada_padre"]
            pnl_usd = (px - entrada) * qty
            pnl_pct = ((px - entrada) / entrada) * 100.0
            lineas.append(f"Entrada original: ${entrada:,.2f}")
            lineas.append(f"Resultado estimado: ${pnl_usd:+,.2f} ({pnl_pct:+.2f}%)")

    lineas.extend(
        [
            "",
            f"Estado actual cuenta Paper -> Capital (Equity): ${equity:,.2f} | Efectivo: ${cash:,.2f}",
            f"ID de orden: {ej['id']}",
        ]
    )
    return asunto, "\n".join(lineas)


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
    ordenes = obtener_ordenes_recientes(api_key, secret_key, limit=50)

    if modo_prueba:
        abiertas = [
            o
            for o in ordenes
            if str(o.get("status", "")).lower() in ("new", "accepted", "partially_filled", "pending_new")
        ]
        resumen_cola = []
        for o in abiertas:
            sl_px, tp_px = _extraer_sl_tp(o)
            lim = f"${float(o['limit_price']):,.2f}" if o.get("limit_price") else "Market"
            resumen_cola.append(
                f"- {o.get('symbol')}: {str(o.get('side', '')).upper()} {o.get('qty')} @ {lim} "
                f"(SL: {f'${sl_px:,.2f}' if sl_px else 'N/A'} | TP: {f'${tp_px:,.2f}' if tp_px else 'N/A'}) "
                f"[{o.get('status')}]"
            )
        cola_txt = "\n".join(resumen_cola) if resumen_cola else "Sin órdenes pendientes en cola."
        cuerpo = (
            "Prueba exitosa del notificador automático de InverSync Swing Trading.\n\n"
            f"Cuenta Paper: #{cuenta.get('account_number', 'N/A')} ({cuenta.get('status', 'N/A')})\n"
            f"Capital (Equity): ${float(cuenta.get('equity', 0)):,.2f}\n"
            f"Efectivo disponible: ${float(cuenta.get('cash', 0)):,.2f}\n\n"
            f"Órdenes activas en cola:\n{cola_txt}\n\n"
            "El monitor revisará tus ejecuciones automáticamente de lunes a viernes en horario de mercado."
        )
        enviar_correo(
            sender=email_sender,
            app_password=email_pass,
            receiver=email_receiver,
            asunto="[InverSync] Prueba de Notificador Alpaca Paper Exitosa",
            cuerpo=cuerpo,
        )
        print("Correo de prueba enviado correctamente.")
        return

    notified_ids = cargar_estado()
    nuevas = recolectar_ejecuciones_nuevas(ordenes, set(notified_ids))

    if not nuevas:
        print("Sin nuevas ejecuciones en Alpaca Paper.")
        return

    for ej in nuevas:
        asunto, cuerpo = construir_mensaje_ejecucion(ej, cuenta)
        enviar_correo(
            sender=email_sender,
            app_password=email_pass,
            receiver=email_receiver,
            asunto=asunto,
            cuerpo=cuerpo,
        )
        notified_ids.append(ej["id"])
        print(f"Notificación enviada: {asunto}")

    guardar_estado(notified_ids)


if __name__ == "__main__":
    main()
