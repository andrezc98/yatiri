"""AgentCore: policy engine + Cedar policies, MCP gateway + Lambda target, and the managed harness with hooks.

Property values follow the boto3 calls verified live on day one.
"""

import json
from pathlib import Path

import aws_cdk as cdk
from aws_cdk import aws_bedrockagentcore as ac
from aws_cdk import aws_iam as iam
from constructs import Construct

from infra.stacks.compute_stack import ComputeStack
from yatiri.policies import POLICIES

ROOT = Path(__file__).resolve().parents[2]
MODEL_ID = "us.anthropic.claude-sonnet-5-5"  # measured: docs/measurements/models.md
TARGET = "yatiri"
HARNESS = "yatiri"


def _schema(s: dict) -> ac.CfnGatewayTarget.SchemaDefinitionProperty:
    """JSON Schema → Gateway SchemaDefinition (only type/description/items/properties/required are supported)."""
    desc = s.get("description")
    if "enum" in s:
        desc = f"{desc + '. ' if desc else ''}One of: {', '.join(s['enum'])}"
    if "maxLength" in s:
        desc = f"{desc + '. ' if desc else ''}At most {s['maxLength']} characters"
    return ac.CfnGatewayTarget.SchemaDefinitionProperty(
        type=s["type"],
        description=desc,
        required=s.get("required"),
        items=_schema(s["items"]) if "items" in s else None,
        properties={k: _schema(v) for k, v in s.get("properties", {}).items()} or None,
    )


class AgentStack(cdk.Stack):
    def __init__(self, scope: Construct, cid: str, *, compute: ComputeStack, model_id: str = MODEL_ID, **kw):
        super().__init__(scope, cid, **kw)
        cdk.Tags.of(self).add("Project", "yatiri")
        acct, region = self.account, self.region
        agentcore = iam.ServicePrincipal(
            "bedrock-agentcore.amazonaws.com", conditions={"StringEquals": {"aws:SourceAccount": acct}}
        )

        # --- policy engine (Cedar) ---
        engine = ac.CfnPolicyEngine(
            self, "PolicyEngine", name="yatiri_pe", description="Yatiri tool-call rules"
        )

        # --- gateway (MCP, IAM inbound, policy engine enforced) ---
        gw_role = iam.Role(self, "GatewayRole", assumed_by=agentcore)
        compute.tools_fn.grant_invoke(gw_role)
        gw_role.add_to_policy(
            iam.PolicyStatement(
                actions=[
                    "bedrock-agentcore:GetPolicyEngine",
                    "bedrock-agentcore:AuthorizeAction",
                    "bedrock-agentcore:PartiallyAuthorizeActions",
                ],
                resources=[
                    f"arn:aws:bedrock-agentcore:{region}:{acct}:policy-engine/*",
                    f"arn:aws:bedrock-agentcore:{region}:{acct}:gateway/*",
                ],
            )
        )
        gw_role.add_to_policy(iam.PolicyStatement(actions=["bedrock:InvokeGuardrailChecks"], resources=["*"]))
        gateway = ac.CfnGateway(
            self,
            "Gateway",
            name="yatiri-gw",
            authorizer_type="AWS_IAM",
            protocol_type="MCP",
            role_arn=gw_role.role_arn,
            policy_engine_configuration=ac.CfnGateway.GatewayPolicyEngineConfigurationProperty(
                arn=engine.attr_policy_engine_arn, mode="ENFORCE"
            ),
        )
        gateway.node.add_dependency(gw_role)

        tools = json.loads((ROOT / "src/yatiri/tools/schemas.json").read_text())
        target = ac.CfnGatewayTarget(
            self,
            "ToolsTarget",
            name=TARGET,
            gateway_identifier=gateway.attr_gateway_identifier,
            credential_provider_configurations=[
                ac.CfnGatewayTarget.CredentialProviderConfigurationProperty(
                    credential_provider_type="GATEWAY_IAM_ROLE"
                )
            ],
            metadata_configuration=ac.CfnGatewayTarget.MetadataConfigurationProperty(
                allowed_request_headers=["baggage", "traceparent"]
            ),
            target_configuration=ac.CfnGatewayTarget.TargetConfigurationProperty(
                mcp=ac.CfnGatewayTarget.McpTargetConfigurationProperty(
                    lambda_=ac.CfnGatewayTarget.McpLambdaTargetConfigurationProperty(
                        lambda_arn=compute.tools_fn.function_arn,
                        tool_schema=ac.CfnGatewayTarget.ToolSchemaProperty(
                            inline_payload=[
                                ac.CfnGatewayTarget.ToolDefinitionProperty(
                                    name=t["name"],
                                    description=t["description"],
                                    input_schema=_schema(t["inputSchema"]),
                                )
                                for t in tools
                            ]
                        ),
                    )
                )
            ),
        )

        # --- Cedar policies (deny by default; each tool permitted explicitly) ---
        res = f'AgentCore::Gateway::"{gateway.attr_gateway_arn}"'

        def action(tool: str) -> str:
            return f'AgentCore::Action::"{TARGET}___{tool}"'

        cond = {  # Cedar `when` clause per policy; tool lists come from yatiri.policies (shared with the trace)
            "permit_reads": "",
            "permit_small_payouts": " when { context.input.amount_cents <= 5000 }",
            "permit_clean_handoff": ' when guardrails { BedrockGuardrails::PromptAttack(["PROMPT_INJECTION","JAILBREAK"], '
            '[context.input.summary]).maxConfidenceScore().lessThanOrEqual(decimal("0.4")) }',
        }
        statements = {  # one statement per policy (CreatePolicy rule)
            name: f"permit (principal, action in [{', '.join(action(t) for t in p['tools'])}], resource == {res})"
            + cond[name]
            + ";"
            for name, p in POLICIES.items()
        }
        for name, stmt in statements.items():
            policy = ac.CfnPolicy(
                self,
                name.title().replace("_", ""),
                name=name,
                policy_engine_id=engine.attr_policy_engine_id,
                validation_mode="IGNORE_ALL_FINDINGS",
                definition=ac.CfnPolicy.PolicyDefinitionProperty(
                    policy=ac.CfnPolicy.PolicyStatementProperty(statement=stmt)
                ),
            )
            policy.add_dependency(target)

        # --- harness (managed agent loop) ---
        h_role = iam.Role(self, "HarnessRole", assumed_by=agentcore)
        h_role.add_to_policy(
            iam.PolicyStatement(
                actions=["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
                resources=["arn:aws:bedrock:*::foundation-model/*", f"arn:aws:bedrock:*:{acct}:*"],
            )
        )
        h_role.add_to_policy(
            iam.PolicyStatement(
                actions=["bedrock-agentcore:InvokeGateway"], resources=[gateway.attr_gateway_arn]
            )
        )
        h_role.add_to_policy(
            iam.PolicyStatement(
                actions=[
                    "bedrock-agentcore:CreateEvent",
                    "bedrock-agentcore:GetEvent",
                    "bedrock-agentcore:ListEvents",
                    "bedrock-agentcore:DeleteEvent",
                    "bedrock-agentcore:RetrieveMemoryRecords",
                ],
                resources=[f"arn:aws:bedrock-agentcore:{region}:{acct}:memory/{HARNESS}-*"],
            )
        )
        h_role.add_to_policy(
            iam.PolicyStatement(
                actions=[
                    "logs:CreateLogGroup",
                    "logs:CreateLogStream",
                    "logs:PutLogEvents",
                    "logs:DescribeLogStreams",
                    "logs:DescribeLogGroups",
                    "xray:PutTraceSegments",
                    "xray:PutTelemetryRecords",
                    "xray:GetSamplingRules",
                    "xray:GetSamplingTargets",
                    "cloudwatch:PutMetricData",
                    "ecr-public:GetAuthorizationToken",
                    "sts:GetServiceBearerToken",
                    "bedrock-agentcore:GetWorkloadAccessToken",
                    "bedrock-agentcore:GetWorkloadAccessTokenForJWT",
                ],
                resources=["*"],
            )
        )
        compute.hooks_fn.grant_invoke(h_role)

        hook_target = ac.CfnHarness.HarnessHookTargetProperty(
            lambda_=ac.CfnHarness.HarnessHookLambdaTargetProperty(
                arn=compute.hooks_fn.function_arn, failure_mode="deny", timeout_seconds=15
            )
        )
        harness = ac.CfnHarness(
            self,
            "Harness",
            harness_name=HARNESS,
            execution_role_arn=h_role.role_arn,
            # Per-session summaries only: a SEMANTIC strategy stored facts from every customer of every shop under
            # one actor and fed them to other sessions (what-broke #1). The BFF also scopes actorId to shop:payer.
            memory=ac.CfnHarness.HarnessMemoryConfigurationProperty(
                managed_memory_configuration=ac.CfnHarness.HarnessManagedMemoryConfigurationProperty(
                    strategies=["SUMMARIZATION"]
                )
            ),
            model=ac.CfnHarness.HarnessModelConfigurationProperty(
                bedrock_model_config=ac.CfnHarness.HarnessBedrockModelConfigProperty(
                    model_id=model_id, max_tokens=2000
                )
            ),
            system_prompt=[
                ac.CfnHarness.HarnessSystemContentBlockProperty(
                    text=(ROOT / "agent/instructions.md").read_text()
                )
            ],
            tools=[
                ac.CfnHarness.HarnessToolProperty(
                    type="agentcore_gateway",
                    name="yatiri-gw",
                    config=ac.CfnHarness.HarnessToolConfigurationProperty(
                        agent_core_gateway=ac.CfnHarness.HarnessAgentCoreGatewayConfigProperty(
                            gateway_arn=gateway.attr_gateway_arn,
                            outbound_auth=ac.CfnHarness.HarnessGatewayOutboundAuthProperty(aws_iam={}),
                        )
                    ),
                ),
                ac.CfnHarness.HarnessToolProperty(
                    type="inline_function",
                    name="confirm_refund",
                    config=ac.CfnHarness.HarnessToolConfigurationProperty(
                        inline_function=ac.CfnHarness.HarnessInlineFunctionConfigProperty(
                            description="Show the customer the refund card and wait for their confirmation.",
                            input_schema={
                                "type": "object",
                                "properties": {"card_hash": {"type": "string"}},
                                "required": ["card_hash"],
                            },
                        )
                    ),
                ),
            ],
            allowed_tools=["@yatiri-gw", "@confirm_refund"],
            hooks=[
                ac.CfnHarness.HarnessHookProperty(
                    before_invocation=ac.CfnHarness.HarnessBeforeInvocationHookProperty(
                        name="gate", target=hook_target
                    )
                ),
                ac.CfnHarness.HarnessHookProperty(
                    before_tool_call=ac.CfnHarness.HarnessBeforeToolCallHookProperty(
                        name="tool_checks", target=hook_target
                    )
                ),
            ],
            max_iterations=12,
            timeout_seconds=120,
        )
        harness.node.add_dependency(h_role)
        harness.add_dependency(target)

        for k, v in {
            "HarnessArn": harness.attr_arn,
            "GatewayArn": gateway.attr_gateway_arn,
            "PolicyEngineArn": engine.attr_policy_engine_arn,
        }.items():
            cdk.CfnOutput(self, k, value=v)
