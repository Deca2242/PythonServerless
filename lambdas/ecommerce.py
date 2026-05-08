import json
import os
import uuid
from decimal import Decimal

import boto3
from boto3.dynamodb.conditions import Attr, Key

# ── Configuracion ────────────────────────────────────────────────────────────

ENDPOINT = os.environ.get("AWS_ENDPOINT_URL")
REGION   = os.environ.get("AWS_DEFAULT_REGION", "us-east-1")
TABLA    = os.environ["TABLA_PRODUCTOS"]

_dynamodb = boto3.resource("dynamodb", endpoint_url=ENDPOINT, region_name=REGION)
tabla     = _dynamodb.Table(TABLA)

# ── Helpers ──────────────────────────────────────────────────────────────────

def _resp(status: int, body):
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body, default=str),
    }

def _ok(body):
    return _resp(200, body)

def _created(body):
    return _resp(201, body)

def _bad(msg: str):
    return _resp(400, {"error": msg})

def _not_found(msg: str):
    return _resp(404, {"error": msg})

def _to_decimal(obj):
    """Convierte floats en dicts/listas a Decimal (DynamoDB no acepta float)."""
    if isinstance(obj, float):
        return Decimal(str(obj))
    if isinstance(obj, dict):
        return {k: _to_decimal(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_to_decimal(i) for i in obj]
    return obj

def _body(event) -> dict:
    raw = event.get("body") or "{}"
    if isinstance(raw, str):
        return json.loads(raw)
    return raw

def _qp(event) -> dict:
    return event.get("queryStringParameters") or {}

def _path(event) -> dict:
    return event.get("pathParameters") or {}

# ── Usuarios ─────────────────────────────────────────────────────────────────

def listar_usuarios(event):
    """GET /users — devuelve todos los perfiles (scan con filtro SK=#PROFILE)."""
    resp = tabla.scan(FilterExpression=Attr("SK").eq("#PROFILE"))
    return _ok({"usuarios": resp.get("Items", [])})


def crear_usuario(event):
    """
    POST /users
    Body: { "userId": "luisa", "name": "Luisa", "email": "l@x.com" }
    Opcionalmente: { "addresses": [...], "payments": [...] }
    """
    data = _body(event)
    user_id = data.get("userId") or str(uuid.uuid4())

    tabla.put_item(Item={
        "PK": f"USER#{user_id}",
        "SK": "#PROFILE",
        "name":  data.get("name", ""),
        "email": data.get("email", ""),
    })

    for i, addr in enumerate(data.get("addresses", []), 1):
        tabla.put_item(Item={
            "PK":     f"USER#{user_id}",
            "SK":     f"ADDRESS#addr{i}",
            "street": addr.get("street", ""),
            "city":   addr.get("city", ""),
        })

    for i, pay in enumerate(data.get("payments", []), 1):
        tabla.put_item(Item={
            "PK":    f"USER#{user_id}",
            "SK":    f"PAYMENT#pay{i}",
            "type":  pay.get("type", ""),
            "last4": pay.get("last4", ""),
        })

    return _created({"userId": user_id, "mensaje": "Usuario creado"})


def obtener_usuario(event):
    """
    GET /users/{userId}
    Devuelve todas las entidades del usuario (perfil, direcciones, pagos, pedidos).
    """
    user_id = _path(event).get("userId")
    if not user_id:
        return _bad("userId requerido")

    resp = tabla.query(KeyConditionExpression=Key("PK").eq(f"USER#{user_id}"))
    items = resp.get("Items", [])

    if not items:
        return _not_found(f"Usuario {user_id} no encontrado")

    resultado = {"userId": user_id, "perfil": {}, "direcciones": [], "pagos": [], "ordenes": []}
    for item in items:
        sk = item["SK"]
        if sk == "#PROFILE":
            resultado["perfil"] = {k: v for k, v in item.items() if k not in ("PK", "SK")}
        elif sk.startswith("ADDRESS#"):
            resultado["direcciones"].append({k: v for k, v in item.items() if k not in ("PK", "SK")})
        elif sk.startswith("PAYMENT#"):
            resultado["pagos"].append({k: v for k, v in item.items() if k not in ("PK", "SK")})
        elif sk.startswith("ORDER#"):
            resultado["ordenes"].append({k: v for k, v in item.items() if k not in ("PK", "SK")})

    return _ok(resultado)


def borrar_usuario(event):
    """
    DELETE /users/{userId}
    Elimina el perfil, direcciones, pagos y resumenes de pedidos del usuario.
    """
    user_id = _path(event).get("userId")
    if not user_id:
        return _bad("userId requerido")

    resp = tabla.query(KeyConditionExpression=Key("PK").eq(f"USER#{user_id}"))
    items = resp.get("Items", [])

    if not items:
        return _not_found(f"Usuario {user_id} no encontrado")

    with tabla.batch_writer() as batch:
        for item in items:
            batch.delete_item(Key={"PK": item["PK"], "SK": item["SK"]})

    return _ok({"mensaje": f"Usuario {user_id} eliminado ({len(items)} registros)"})

# ── Ordenes ──────────────────────────────────────────────────────────────────

def listar_ordenes(event):
    """
    GET /orders
    Query params opcionales:
      - userId  + status  -> usa GSI1 (pedidos del usuario filtrados por estado)
      - userId  (solo)    -> query por PK=USER#{userId} SK begins_with ORDER#
    Sin params            -> scan completo de metadatas de ordenes
    """
    qp      = _qp(event)
    user_id = qp.get("userId")
    status  = qp.get("status")

    if user_id and status:
        resp = tabla.query(
            IndexName="GSI1-UserStatus-Date",
            KeyConditionExpression=Key("GSI1PK").eq(f"USER#{user_id}#STATUS#{status}"),
        )
        return _ok({"ordenes": resp.get("Items", [])})

    if user_id:
        resp = tabla.query(
            KeyConditionExpression=(
                Key("PK").eq(f"USER#{user_id}") & Key("SK").begins_with("ORDER#")
            )
        )
        return _ok({"ordenes": resp.get("Items", [])})

    resp = tabla.scan(FilterExpression=Attr("SK").eq("#METADATA"))
    return _ok({"ordenes": resp.get("Items", [])})


def crear_orden(event):
    """
    POST /orders
    Body:
    {
      "userId":          "luisa",
      "orderId":         "ORD001",          (opcional, se genera si falta)
      "status":          "pending",
      "total":           150.0,
      "shippingAddress": "Calle 10 Bogota",
      "date":            "2024-03-15",
      "dateTime":        "2024-03-15T10:00Z",
      "items": [
        { "productId": "laptop-xps", "productName": "Laptop XPS",
          "qty": 1, "unitPrice": 1200, "subtotal": 1200 }
      ]
    }
    """
    data    = _body(event)
    user_id = data.get("userId")
    if not user_id:
        return _bad("userId requerido")

    order_id  = data.get("orderId") or str(uuid.uuid4())
    status    = data.get("status", "pending")
    total     = Decimal(str(data.get("total", 0)))
    address   = data.get("shippingAddress", "")
    date      = data.get("date", "")
    date_time = data.get("dateTime", date + "T00:00Z")
    items     = data.get("items", [])

    # Resumen en la particion del usuario (para GSI1)
    tabla.put_item(Item={
        "PK":              f"USER#{user_id}",
        "SK":              f"ORDER#{date_time}#{order_id}",
        "orderId":         order_id,
        "status":          status,
        "total":           total,
        "shippingAddress": address,
        "GSI1PK":          f"USER#{user_id}#STATUS#{status}",
        "GSI1SK":          date_time,
    })

    # Metadata de la orden
    tabla.put_item(Item={
        "PK":              f"ORDER#{order_id}",
        "SK":              "#METADATA",
        "userId":          f"USER#{user_id}",
        "status":          status,
        "total":           total,
        "date":            date,
        "shippingAddress": address,
    })

    # Items
    for item in items:
        tabla.put_item(Item=_to_decimal({
            "PK":          f"ORDER#{order_id}",
            "SK":          f"ITEM#{item['productId']}",
            "productName": item.get("productName", ""),
            "qty":         item.get("qty", 1),
            "unitPrice":   item.get("unitPrice", 0),
            "subtotal":    item.get("subtotal", 0),
        }))

    return _created({
        "orderId": order_id,
        "mensaje": f"Orden creada con {len(items)} item(s)",
    })


def obtener_orden(event):
    """GET /orders/{orderId} — devuelve metadata + todos los items de la orden."""
    order_id = _path(event).get("orderId")
    if not order_id:
        return _bad("orderId requerido")

    resp  = tabla.query(KeyConditionExpression=Key("PK").eq(f"ORDER#{order_id}"))
    items = resp.get("Items", [])

    if not items:
        return _not_found(f"Orden {order_id} no encontrada")

    metadata  = {}
    productos = []
    for item in items:
        sk = item["SK"]
        data = {k: v for k, v in item.items() if k not in ("PK", "SK")}
        if sk == "#METADATA":
            metadata = data
        elif sk.startswith("ITEM#"):
            data["productId"] = sk.replace("ITEM#", "")
            productos.append(data)

    return _ok({"orderId": order_id, "metadata": metadata, "items": productos})

# ── Router ───────────────────────────────────────────────────────────────────

_RUTAS = {
    ("GET",    "/users"):             listar_usuarios,
    ("POST",   "/users"):             crear_usuario,
    ("GET",    "/users/{userId}"):    obtener_usuario,
    ("DELETE", "/users/{userId}"):    borrar_usuario,
    ("GET",    "/orders"):            listar_ordenes,
    ("POST",   "/orders"):            crear_orden,
    ("GET",    "/orders/{orderId}"):  obtener_orden,
}


def handler(event, context):
    print("Evento:", json.dumps(event, default=str))
    metodo   = event.get("httpMethod", "")
    recurso  = event.get("resource", "")
    clave    = (metodo, recurso)
    fn       = _RUTAS.get(clave)
    if fn is None:
        return _resp(404, {"error": f"Ruta no encontrada: {metodo} {recurso}"})
    try:
        return fn(event)
    except Exception as exc:
        print("Error:", exc)
        return _resp(500, {"error": str(exc)})
