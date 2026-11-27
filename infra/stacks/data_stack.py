"""Tables and signing secrets. Hackathon stacks: everything is destroyed with the stack."""

import aws_cdk as cdk
from aws_cdk import aws_dynamodb as ddb
from aws_cdk import aws_secretsmanager as sm
from constructs import Construct

S = ddb.AttributeType.STRING


class DataStack(cdk.Stack):
    def __init__(self, scope: Construct, cid: str, **kw):
        super().__init__(scope, cid, **kw)
        cdk.Tags.of(self).add("Project", "yatiri")

        def table(logical: str, name: str, pk: str, sk: str | None = None) -> ddb.Table:
            return ddb.Table(
                self,
                logical,
                table_name=name,
                partition_key=ddb.Attribute(name=pk, type=S),
                sort_key=ddb.Attribute(name=sk, type=S) if sk else None,
                billing_mode=ddb.BillingMode.PAY_PER_REQUEST,
                removal_policy=cdk.RemovalPolicy.DESTROY,
            )

        self.ledger = table("LedgerTable", "yatiri-ledger", "pk", "sk")  # pk = shop_id (IAM LeadingKeys)
        self.sessions = table("SessionsTable", "yatiri-sessions", "pk")
        self.trace = table("TraceTable", "yatiri-trace", "session_id", "sk")
        self.cases = table("CasesTable", "yatiri-cases", "shop_id", "case_id")
        self.pagos = table("PagosTable", "yatiri-pagos", "pk")
        self.audit = table("AuditTable", "yatiri-pagos-audit", "pk")

        def secret(logical: str, name: str) -> sm.Secret:
            return sm.Secret(
                self,
                logical,
                secret_name=name,
                generate_secret_string=sm.SecretStringGenerator(password_length=48, exclude_punctuation=True),
                removal_policy=cdk.RemovalPolicy.DESTROY,
            )

        self.agent_secret = secret("AgentSecret", "yatiri/pagos/agent-key")
        self.owner_secret = secret("OwnerSecret", "yatiri/pagos/owner-key")

        for k, v in {
            "LedgerTableName": self.ledger.table_name,
            "SessionsTableName": self.sessions.table_name,
            "TraceTableName": self.trace.table_name,
            "CasesTableName": self.cases.table_name,
            "PagosTableName": self.pagos.table_name,
            "AuditTableName": self.audit.table_name,
            "AgentSecretArn": self.agent_secret.secret_arn,
            "OwnerSecretArn": self.owner_secret.secret_arn,
        }.items():
            cdk.CfnOutput(self, k, value=v)
