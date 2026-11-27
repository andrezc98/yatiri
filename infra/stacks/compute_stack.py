"""Lambdas (Pagos API, tools, hooks) and the shop-scoped tenant role."""

from pathlib import Path

import aws_cdk as cdk
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from constructs import Construct

from infra.stacks.data_stack import DataStack

SRC = str(Path(__file__).resolve().parents[2] / "src")


class ComputeStack(cdk.Stack):
    def __init__(
        self, scope: Construct, cid: str, *, data: DataStack, decider_url: str, decider_arn: str, **kw
    ):
        super().__init__(scope, cid, **kw)
        cdk.Tags.of(self).add("Project", "yatiri")
        code = lambda_.Code.from_asset(SRC, exclude=["**/__pycache__", "*.egg-info"])

        def fn(logical: str, handler: str, env: dict, timeout_s: int = 30) -> lambda_.Function:
            return lambda_.Function(
                self,
                logical,
                function_name=f"yatiri-{logical.removesuffix('Fn').lower()}",
                runtime=lambda_.Runtime.PYTHON_3_13,
                architecture=lambda_.Architecture.ARM_64,
                handler=handler,
                code=code,
                memory_size=512,
                timeout=cdk.Duration.seconds(timeout_s),
                environment=env,
            )

        # --- Pagos API: the payout provider mock; enforces its own caps ---
        self.pagos_fn = fn(
            "PagosFn",
            "yatiri.pagos.handler.handler",
            {
                "LEDGER_TABLE": data.ledger.table_name,
                "PAGOS_TABLE": data.pagos.table_name,
                "PAGOS_AUDIT_TABLE": data.audit.table_name,
                "PAGOS_AGENT_SECRET_ARN": data.agent_secret.secret_arn,
                "PAGOS_OWNER_SECRET_ARN": data.owner_secret.secret_arn,
            },
        )
        pagos_url = self.pagos_fn.add_function_url(auth_type=lambda_.FunctionUrlAuthType.AWS_IAM)
        data.ledger.grant_read_data(self.pagos_fn)
        data.pagos.grant_read_write_data(self.pagos_fn)
        data.audit.grant(self.pagos_fn, "dynamodb:PutItem")
        self.pagos_fn.add_to_role_policy(
            iam.PolicyStatement(
                effect=iam.Effect.DENY,
                actions=["dynamodb:UpdateItem", "dynamodb:DeleteItem", "dynamodb:BatchWriteItem"],
                resources=[data.audit.table_arn],
            )
        )
        data.agent_secret.grant_read(self.pagos_fn)
        data.owner_secret.grant_read(self.pagos_fn)

        # --- tools Lambda (Gateway target): no direct ledger access; reads it through the tenant role ---
        self.tools_fn = fn(
            "ToolsFn",
            "yatiri.tools.handler.handler",
            {
                "SESSIONS_TABLE": data.sessions.table_name,
                "TRACE_TABLE": data.trace.table_name,
                "CASES_TABLE": data.cases.table_name,
                "PAGOS_TABLE": data.pagos.table_name,
                "LEDGER_TABLE": data.ledger.table_name,
                "PAGOS_URL": pagos_url.url,
                "PAGOS_AGENT_SECRET_ARN": data.agent_secret.secret_arn,
            },
        )
        data.sessions.grant_read_write_data(self.tools_fn)
        data.trace.grant_write_data(self.tools_fn)
        data.cases.grant_read_write_data(self.tools_fn)
        data.pagos.grant(self.tools_fn, "dynamodb:GetItem")
        data.agent_secret.grant_read(
            self.tools_fn
        )  # only the agent key; the owner key stays with the BFF/owner
        pagos_url.grant_invoke_url(self.tools_fn)

        self.tenant_role = iam.Role(
            self,
            "TenantRole",
            role_name="yatiri-tenant",
            assumed_by=iam.SessionTagsPrincipal(iam.ArnPrincipal(self.tools_fn.role.role_arn)),
            description="Shop-scoped ledger reads: LeadingKeys must equal the session tag shop_id",
        )
        self.tenant_role.add_to_policy(
            iam.PolicyStatement(
                actions=["dynamodb:Query", "dynamodb:GetItem"],
                resources=[data.ledger.table_arn],
                conditions={
                    "ForAllValues:StringEquals": {"dynamodb:LeadingKeys": ["${aws:PrincipalTag/shop_id}"]}
                },
            )
        )
        self.tools_fn.add_to_role_policy(
            iam.PolicyStatement(
                actions=["sts:AssumeRole", "sts:TagSession"], resources=[self.tenant_role.role_arn]
            )
        )
        self.tools_fn.add_environment("TENANT_ROLE_ARN", self.tenant_role.role_arn)

        # --- hooks Lambda: Decider gate + session/field checks ---
        self.hooks_fn = fn(
            "HooksFn",
            "yatiri.hooks.handler.handler",
            {
                "SESSIONS_TABLE": data.sessions.table_name,
                "TRACE_TABLE": data.trace.table_name,
                "DECIDER_URL": decider_url,
                "DECIDER_TIMEOUT_S": "12",  # warm calls take 5–12 s on Graviton2; must stay < the 15 s hook timeout
            },
            timeout_s=15,
        )
        data.sessions.grant_read_write_data(self.hooks_fn)
        data.trace.grant_write_data(self.hooks_fn)
        sagemaker = ":sagemaker:" in decider_arn
        self.hooks_fn.add_to_role_policy(
            iam.PolicyStatement(
                actions=["sagemaker:InvokeEndpoint"]
                if sagemaker
                else ["lambda:InvokeFunctionUrl", "lambda:InvokeFunction"],  # both, for URLs since Oct 2025
                resources=[decider_arn],
            )
        )

        for k, v in {
            "PagosUrl": pagos_url.url,
            "ToolsFunctionArn": self.tools_fn.function_arn,
            "HooksFunctionArn": self.hooks_fn.function_arn,
            "TenantRoleArn": self.tenant_role.role_arn,
        }.items():
            cdk.CfnOutput(self, k, value=v)
