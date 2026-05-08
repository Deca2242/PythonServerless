import aws_cdk as cdk
from aws_cdk import aws_dynamodb as dynamodb
from constructs import Construct


class PersistenceStack(cdk.Stack):
    """
    Stack de persistencia: tabla single-table 'MercadoGlobal'.

    Esquema de claves
    -----------------
    Tabla base  : PK (S) HASH  |  SK (S) RANGE
    GSI1        : GSI1PK (S) HASH  |  GSI1SK (S) RANGE  (proyeccion ALL)

    Patrones de acceso
    ------------------
    Entidad             PK                      SK
    ──────────────────────────────────────────────────────────────────
    Perfil usuario      USER#{userId}           #PROFILE
    Direccion           USER#{userId}           ADDRESS#{addrId}
    Pago                USER#{userId}           PAYMENT#{payId}
    Resumen pedido      USER#{userId}           ORDER#{fecha}#{orderId}
    Metadata pedido     ORDER#{orderId}         #METADATA
    Item de pedido      ORDER#{orderId}         ITEM#{productId}

    GSI1 (pedidos por usuario+estado ordenados por fecha)
    ──────────────────────────────────────────────────────
    GSI1PK = USER#{userId}#STATUS#{status}
    GSI1SK = {fecha ISO}
    """

    def __init__(self, scope: Construct, construct_id: str, **kwargs):
        super().__init__(scope, construct_id, **kwargs)

        self.tabla = dynamodb.Table(
            self,
            "MercadoGlobal",
            table_name="MercadoGlobal",
            partition_key=dynamodb.Attribute(
                name="PK",
                type=dynamodb.AttributeType.STRING,
            ),
            sort_key=dynamodb.Attribute(
                name="SK",
                type=dynamodb.AttributeType.STRING,
            ),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            removal_policy=cdk.RemovalPolicy.DESTROY,
        )

        self.tabla.add_global_secondary_index(
            index_name="GSI1-UserStatus-Date",
            partition_key=dynamodb.Attribute(
                name="GSI1PK",
                type=dynamodb.AttributeType.STRING,
            ),
            sort_key=dynamodb.Attribute(
                name="GSI1SK",
                type=dynamodb.AttributeType.STRING,
            ),
            projection_type=dynamodb.ProjectionType.ALL,
        )

        cdk.CfnOutput(
            self,
            "NombreTabla",
            value=self.tabla.table_name,
            description="Tabla MercadoGlobal desplegada en MiniStack",
        )
