import aws_cdk as cdk
from constructs import Construct


class CoreStack(cdk.Stack):
    """Stack base del proyecto. Placeholder para recursos compartidos (VPC, IAM, etc.)."""

    def __init__(self, scope: Construct, construct_id: str, **kwargs):
        super().__init__(scope, construct_id, **kwargs)
