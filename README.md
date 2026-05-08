# Reto Arquitectura Serverless con Docker

MonoRepo en **Python** que define infraestructura con **AWS CDK**, la despliega contra **MiniStack** con **`cdklocal`**, y expone una **API REST** (API Gateway + Lambda) que habla con una tabla **DynamoDB single-table** llamada `MercadoGlobal`.

## Cómo encajan las piezas

1. **MiniStack** (`ministack_aws`): simula AWS en `http://127.0.0.1:4566`. Ahí viven DynamoDB, Lambda, API Gateway, CloudFormation, S3 (bootstrap CDK), etc.
2. **Contenedor CDK** (`cdk_entorno`): tiene Python 3.12, Node.js y los CLI `cdk` / `cdklocal`. Desde ahí ejecutas `cdklocal bootstrap` y `cdklocal deploy` sobre ese mismo endpoint local.
3. **Patrón sidecar**: `cdk_entorno` usa `network_mode: service:ministack`. Comparte red con MiniStack; para ese proceso todo AWS está en **`localhost:4566`**. Así **`cdklocal`** puede publicar artefactos en S3 sin resolver URLs tipo `bucket.ministack` (que fallan en redes Docker normales).
4. **`python3 app.py`** (definido en `cdk.json`): CDK sintetiza plantillas CloudFormation para tres stacks y CloudFormation en MiniStack los crea o actualiza.
5. **API Gateway** enruta peticiones HTTP a una única **Lambda** [`lambdas/ecommerce.py`](lambdas/ecommerce.py). El handler mira `httpMethod` y `resource` (plantillas tipo `/users`, `/orders/{orderId}`) y ejecuta la función correspondiente.
6. **DynamoDB** guarda usuarios, direcciones, pagos y órdenes en una sola tabla con claves compuestas `PK` + `SK` y un **GSI** para consultar pedidos por usuario y estado.

```mermaid
flowchart LR
  subgraph host [Tu máquina]
    Curl[curl / navegador]
  end
  subgraph compose [Docker Compose]
    subgraph stack_sidecar [Misma red que ministack]
      MiniStack[MiniStack :4566]
      CDKEnv[cdk_entorno]
    end
  end
  Curl -->|"REST"| MiniStack
  CDKEnv -->|"cdklocal deploy"| MiniStack
  MiniStack --> APIGW[API Gateway]
  APIGW --> Lambda[Lambdas ecommerce]
  Lambda --> DDB["DynamoDB MercadoGlobal"]
```

## Stacks CDK

| Stack              | Archivo                         | Qué crea |
|-------------------|----------------------------------|---------|
| `CoreStack`       | [`infra/core_stack.py`](infra/core_stack.py) | Placeholder (vacío) para recursos base futuros. |
| `PersistenceStack`| [`infra/persistence_stack.py`](infra/persistence_stack.py) | Tabla **`MercadoGlobal`**: `PK` (HASH), `SK` (RANGE), índice global **`GSI1-UserStatus-Date`** (`GSI1PK`, `GSI1SK`). |
| `ApiStack`        | [`infra/api_stack.py`](infra/api_stack.py) | Lambda Python 3.12 + `RestApi`; integración Lambda proxy por recurso/método. |

La entrada CDK es [`app.py`](app.py): registra los tres stacks en ese orden.

## Modelo de datos (single-table `MercadoGlobal`)

Todo va en una tabla; el tipo de entidad se distingue por `PK` y `SK`:

| Entidad              | PK                 | SK ejemplo                         |
|----------------------|--------------------|-----------------------------------|
| Perfil               | `USER#luisa`       | `#PROFILE`                        |
| Dirección            | `USER#luisa`       | `ADDRESS#addr1`                   |
| Pago                 | `USER#luisa`       | `PAYMENT#pay1`                    |
| Resumen de pedido    | `USER#luisa`       | `ORDER#2024-03-15T10:00Z#ORD555` |
| Metadata de pedido   | `ORDER#ORD555`     | `#METADATA`                       |
| Línea de pedido      | `ORDER#ORD555`     | `ITEM#laptop-xps`                 |

**GSI1** permite listar pedidos de un usuario filtrados por estado:

- `GSI1PK` = `USER#<userId>#STATUS#<status>`
- `GSI1SK` = fecha/hora ISO del pedido (orden cronológico)

La Lambda convierte números a `Decimal` antes de escribir en DynamoDB (no se admiten `float` nativos).

## API REST (Lambda)

Base URL en MiniStack (sustituye `<API_ID>` por el que imprime `cdklocal deploy` en `ApiStack.UrlApi`):

```text
http://127.0.0.1:4566/restapis/<API_ID>/prod/_user_request_
```

Los paths van **después** de `_user_request_` (sin barra extra entre `_user_request_` y `users` si tu cliente ya pone `/users`; normalmente es `_user_request_/users`).

### Endpoints

| Método | Ruta | Descripción |
|--------|------|-------------|
| `GET` | `/users` | Lista perfiles (`scan` filtrado por `SK = #PROFILE`). |
| `POST` | `/users` | Crea usuario; body JSON con `userId`, `name`, `email`; opcional `addresses[]`, `payments[]`. |
| `GET` | `/users/{userId}` | `query` por partición del usuario; agrupa perfil, direcciones, pagos y líneas de pedido del usuario. |
| `DELETE` | `/users/{userId}` | Borra todas las filas con ese `PK` de usuario (no borra órdenes en `ORDER#...`; ver nota abajo). |
| `GET` | `/orders` | Sin query: `scan` de `#METADATA`. Con `?userId=` y `?status=`: **query en GSI1**. Solo `userId`: pedidos del usuario (`SK begins_with ORDER#`). |
| `POST` | `/orders` | Crea resumen en `USER#`, metadata en `ORDER#`, e ítems `ITEM#...`. |
| `GET` | `/orders/{orderId}` | Metadata + todos los ítems de esa orden. |

**Nota sobre `DELETE /users/{userId}`:** solo elimina items cuya `PK` es `USER#...`. Las filas `ORDER#ORDxxx` (metadata e ítems) siguen existiendo; para borrarlas habría que ampliar la Lambda o usar otro flujo.

## Estructura del repositorio

```text
Python/
├── docker-compose.yml       # MiniStack + contenedor CDK (sidecar)
├── Dockerfile.cdk           # Imagen con Python 3.12, Node 22, aws-cdk, aws-cdk-local
├── app.py                   # Registra CoreStack, PersistenceStack, ApiStack
├── cdk.json
├── requirements.txt
├── .gitignore
├── infra/
│   ├── core_stack.py
│   ├── persistence_stack.py # Tabla MercadoGlobal + GSI1
│   └── api_stack.py         # Lambda + API Gateway
└── lambdas/
    └── ecommerce.py       # Router HTTP → operaciones DynamoDB
```

## Variables de entorno relevantes

### En `docker-compose` (`cdk_entorno`)

| Variable | Uso |
|----------|-----|
| `AWS_ENDPOINT_URL` | `http://localhost:4566` — cliente AWS CLI/SDK dentro del contenedor. |
| `AWS_DEFAULT_REGION` | `us-east-1` |
| `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` | Credenciales ficticias estándar para emuladores locales. |

### En la Lambda (inyectadas por CDK)

| Variable | Uso |
|----------|-----|
| `TABLA_PRODUCTOS` | Nombre físico de la tabla (`MercadoGlobal`). |
| `AWS_ENDPOINT_URL` | `http://localhost:4566` — la Lambda corre en el mismo namespace de red que MiniStack. |

## Cómo ejecutarlo

### 1. Levantar contenedores

```bash
docker compose up -d --build
docker compose ps   # ministack_aws healthy, cdk_entorno Up
```

### 2. Bootstrap (primera vez o si MiniStack perdió estado)

```bash
docker compose exec cdk_local cdklocal bootstrap
```

### 3. Desplegar infraestructura

```bash
docker compose exec cdk_local cdklocal deploy --all --require-approval never
```

Copia el `API_ID` del output, por ejemplo:

`ApiStack.UrlApi = https://<API_ID>.execute-api.us-east-1.amazonaws.com/...`

### 4. Probar la API (ejemplos)

```bash
API_ID=<tu_api_id>
BASE="http://127.0.0.1:4566/restapis/${API_ID}/prod/_user_request_"

# Crear usuario
curl -s -X POST "${BASE}/users" \
  -H "Content-Type: application/json" \
  -d '{"userId":"luisa","name":"Luisa","email":"l@x.com"}'

# Crear pedido con ítems
curl -s -X POST "${BASE}/orders" \
  -H "Content-Type: application/json" \
  -d '{"userId":"luisa","orderId":"ORD555","status":"pending","total":100,"shippingAddress":"Calle 1","date":"2024-01-01","dateTime":"2024-01-01T12:00Z","items":[{"productId":"p1","productName":"Producto","qty":1,"unitPrice":100,"subtotal":100}]}'

# Consultar usuario y pedidos por estado (GSI)
curl -s "${BASE}/users/luisa"
curl -s "${BASE}/orders?userId=luisa&status=pending"
```

## Notas técnicas

- **`cloud_watch_role=False`** en API Gateway evita el recurso `AWS::ApiGateway::Account`, que MiniStack no implementa.
- Si cambias código en `lambdas/` o `infra/`, vuelve a ejecutar `cdklocal deploy` para actualizar la Lambda o los recursos.
- Si borras volúmenes o reinicias MiniStack “desde cero”, repite **bootstrap** + **deploy**.
- El nombre `TABLA_PRODUCTOS` en variables de entorno es histórico; el valor es el nombre real de la tabla (`MercadoGlobal`).
