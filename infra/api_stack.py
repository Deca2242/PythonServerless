import aws_cdk as cdk
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_apigateway as apigw
from constructs import Construct


class ApiStack(cdk.Stack):
    """Stack de API: Lambda ecommerce + API Gateway REST sobre MercadoGlobal."""

    def __init__(self, scope: Construct, construct_id: str, persistence_stack, **kwargs):
        super().__init__(scope, construct_id, **kwargs)

        fn = lambda_.Function(
            self,
            "EcommerceLambda",
            runtime=lambda_.Runtime.PYTHON_3_12,
            handler="ecommerce.handler",
            code=lambda_.Code.from_asset("lambdas"),
            environment={
                "TABLA_PRODUCTOS": persistence_stack.tabla.table_name,
                # La Lambda corre dentro del namespace de red de ministack_aws;
                # boto3 apunta al emulador local via localhost.
                "AWS_ENDPOINT_URL": "http://localhost:4566",
            },
        )

        persistence_stack.tabla.grant_read_write_data(fn)

        # cloud_watch_role=False evita AWS::ApiGateway::Account (no soportado por MiniStack).
        api = apigw.RestApi(
            self,
            "EcommerceApi",
            cloud_watch_role=False,
            deploy_options=apigw.StageOptions(
                logging_level=apigw.MethodLoggingLevel.OFF,
                data_trace_enabled=False,
            ),
        )

        integracion = apigw.LambdaIntegration(fn)

        # /users
        users = api.root.add_resource("users")
        users.add_method("GET", integracion)   # listar usuarios
        users.add_method("POST", integracion)  # crear usuario

        # /users/{userId}
        usuario = users.add_resource("{userId}")
        usuario.add_method("GET", integracion)     # obtener usuario completo
        usuario.add_method("DELETE", integracion)  # borrar usuario y sus entidades

        # /orders
        orders = api.root.add_resource("orders")
        orders.add_method("GET", integracion)   # listar/filtrar ordenes (query params: userId, status)
        orders.add_method("POST", integracion)  # crear orden con items

        # /orders/{orderId}
        orden = orders.add_resource("{orderId}")
        orden.add_method("GET", integracion)  # obtener metadata + items de una orden

        cdk.CfnOutput(
            self,
            "UrlApi",
            value=api.url,
            description="URL base del API Gateway en MiniStack",
        )
