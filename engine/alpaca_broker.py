import os
from typing import Any, Dict, List, Optional
import requests


class AlpacaPaperBroker:
    """Conector ligero REST v2 para Alpaca Paper Trading con soporte Bracket GTC y Bitácora."""

    PAPER_URL = "https://paper-api.alpaca.markets"
    DATA_URL = "https://data.alpaca.markets"

    def __init__(
        self,
        api_key: Optional[str] = None,
        secret_key: Optional[str] = None,
        paper_only: bool = True,
    ):
        self.api_key = (api_key or os.environ.get("ALPACA_API_KEY", "")).strip()
        self.secret_key = (secret_key or os.environ.get("ALPACA_SECRET_KEY", "")).strip()
        self.base_url = self.PAPER_URL

        if paper_only and "paper-api" not in self.base_url:
            raise ValueError("Candado activo: este conector está restringido a Paper Trading.")

        self.headers = {
            "APCA-API-KEY-ID": self.api_key,
            "APCA-API-SECRET-KEY": self.secret_key,
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    @staticmethod
    def redondear_precio_alpaca(precio: float) -> str:
        """Regla Alpaca: 2 decimales si >= $1.00, 4 decimales si < $1.00."""
        val = float(precio)
        return f"{val:.2f}" if val >= 1.0 else f"{val:.4f}"

    @staticmethod
    def extraer_niveles_bracket(orden: Dict[str, Any]) -> Dict[str, Optional[float]]:
        """Extrae Take Profit y Stop Loss de las patas anidadas (legs) de una orden Bracket."""
        tp_px: Optional[float] = None
        sl_px: Optional[float] = None
        for leg in orden.get("legs") or []:
            tipo = str(leg.get("type", "")).lower()
            if tipo == "limit" and leg.get("limit_price") is not None:
                tp_px = float(leg["limit_price"])
            elif tipo in ("stop", "stop_limit") and leg.get("stop_price") is not None:
                sl_px = float(leg["stop_price"])
        return {"tp_price": tp_px, "sl_price": sl_px}

    def obtener_cuenta(self) -> Dict[str, Any]:
        resp = requests.get(f"{self.base_url}/v2/account", headers=self.headers, timeout=10)
        resp.raise_for_status()
        data = resp.json()
        equity = float(data.get("equity", 0.0))
        return {
            "id": data.get("account_number", "N/A"),
            "status": data.get("status", "UNKNOWN"),
            "equity": equity,
            "cash": float(data.get("cash", 0.0)),
            "buying_power": float(data.get("buying_power", 0.0)),
            "riesgo_030_usd": round(equity * 0.003, 2),
            "daytrade_count": int(data.get("daytrade_count", 0)),
            "trading_blocked": bool(data.get("trading_blocked", False)),
        }

    def obtener_reloj_mercado(self) -> Dict[str, Any]:
        resp = requests.get(f"{self.base_url}/v2/clock", headers=self.headers, timeout=10)
        resp.raise_for_status()
        return resp.json()

    def validar_activo(self, symbol: str) -> Dict[str, Any]:
        tk = symbol.strip().upper()
        resp = requests.get(f"{self.base_url}/v2/assets/{tk}", headers=self.headers, timeout=10)
        resp.raise_for_status()
        return resp.json()

    def obtener_posiciones(self) -> List[Dict[str, Any]]:
        resp = requests.get(f"{self.base_url}/v2/positions", headers=self.headers, timeout=10)
        resp.raise_for_status()
        return resp.json()

    def obtener_ordenes_abiertas(self) -> List[Dict[str, Any]]:
        resp = requests.get(
            f"{self.base_url}/v2/orders",
            headers=self.headers,
            params={"status": "open", "nested": "true"},
            timeout=10,
        )
        resp.raise_for_status()
        return resp.json()

    def obtener_ordenes_cerradas(self, limit: int = 100) -> List[Dict[str, Any]]:
        """Obtiene el historial de órdenes cerradas/ejecutadas para la Bitácora de Trades."""
        resp = requests.get(
            f"{self.base_url}/v2/orders",
            headers=self.headers,
            params={
                "status": "closed",
                "nested": "true",
                "limit": int(limit),
                "direction": "desc",
            },
            timeout=12,
        )
        resp.raise_for_status()
        return resp.json()

    def obtener_historial_equity(
        self,
        period: str = "1M",
        timeframe: str = "1D",
    ) -> Dict[str, Any]:
        """Descarga la evolución diaria del capital (Equity Curve) desde Alpaca Paper."""
        resp = requests.get(
            f"{self.base_url}/v2/account/portfolio/history",
            headers=self.headers,
            params={"period": period, "timeframe": timeframe},
            timeout=12,
        )
        resp.raise_for_status()
        return resp.json()

    def enviar_orden_bracket_gtc(
        self,
        symbol: str,
        qty_entera: int,
        stop_price: float,
        take_profit_price: float,
        limit_entry_price: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Envía una orden Bracket GTC de acciones enteras con Stop Loss y Take Profit anidados."""
        qty = int(qty_entera)
        if qty < 1:
            raise ValueError("Las órdenes Bracket GTC en Alpaca requieren al menos 1 acción entera.")
        if take_profit_price <= stop_price:
            raise ValueError("El Take Profit debe ser mayor al Stop Loss en una compra.")

        payload: Dict[str, Any] = {
            "symbol": symbol.strip().upper(),
            "qty": str(qty),
            "side": "buy",
            "type": "limit" if limit_entry_price else "market",
            "time_in_force": "gtc",
            "order_class": "bracket",
            "extended_hours": False,
            "take_profit": {"limit_price": self.redondear_precio_alpaca(take_profit_price)},
            "stop_loss": {"stop_price": self.redondear_precio_alpaca(stop_price)},
        }
        if limit_entry_price:
            payload["limit_price"] = self.redondear_precio_alpaca(limit_entry_price)

        resp = requests.post(f"{self.base_url}/v2/orders", headers=self.headers, json=payload, timeout=12)
        if not resp.ok:
            raise RuntimeError(f"Error Alpaca ({resp.status_code}): {resp.text}")
        return resp.json()

    def cancelar_orden(self, order_id: str) -> bool:
        """Cancela una orden abierta (incluyendo sus patas Bracket) por su ID."""
        oid = str(order_id).strip()
        if not oid:
            raise ValueError("Se requiere un ID de orden válido para cancelar.")
        resp = requests.delete(f"{self.base_url}/v2/orders/{oid}", headers=self.headers, timeout=10)
        if not resp.ok:
            raise RuntimeError(f"Error al cancelar orden ({resp.status_code}): {resp.text}")
        return True

    def cerrar_posicion(self, symbol: str) -> Dict[str, Any]:
        """Cierra la posición abierta de un ticker y cancela automáticamente sus órdenes SL/TP asociadas."""
        tk = symbol.strip().upper()
        resp = requests.delete(
            f"{self.base_url}/v2/positions/{tk}",
            headers=self.headers,
            params={"cancel_orders": "true"},
            timeout=12,
        )
        if not resp.ok:
            raise RuntimeError(f"Error al cerrar posición {tk} ({resp.status_code}): {resp.text}")
        return resp.json()
