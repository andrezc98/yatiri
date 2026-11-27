import json

import aws_cdk as cdk
from aws_cdk.assertions import Match, Template

from infra.stacks.agent_stack import AgentStack
from infra.stacks.compute_stack import ComputeStack
from infra.stacks.data_stack import DataStack


def synth() -> Template:
    app = cdk.App()
    env = cdk.Environment(account="123456789012", region="us-east-1")
    data = DataStack(app, "YatiriData", env=env)
    compute = ComputeStack(
        app,
        "YatiriCompute",
        data=data,
        decider_url="https://d.example/",
        decider_arn="arn:aws:lambda:us-east-1:123456789012:function:decider",
        env=env,
    )
    return Template.from_stack(AgentStack(app, "YatiriAgent", compute=compute, env=env))


def test_harness_model_hooks_and_tools():
    t = synth()
    h = next(iter(t.find_resources("AWS::BedrockAgentCore::Harness").values()))["Properties"]
    assert h["Model"]["BedrockModelConfig"]["ModelId"] == "us.anthropic.claude-sonnet-5-5"
    hooks = json.dumps(h["Hooks"])
    assert "BeforeInvocation" in hooks and "BeforeToolCall" in hooks
    assert hooks.count('"FailureMode": "deny"') == 2
    assert "@confirm_refund" in h["AllowedTools"] and "@yatiri-gw" in h["AllowedTools"]
    assert h["MaxIterations"] == 12 and h["TimeoutSeconds"] == 120
    assert "nunca" in h["SystemPrompt"][0]["Text"].lower()


def test_gateway_enforces_policy_engine():
    synth().has_resource_properties(
        "AWS::BedrockAgentCore::Gateway",
        {
            "AuthorizerType": "AWS_IAM",
            "ProtocolType": "MCP",
            "PolicyEngineConfiguration": Match.object_like({"Mode": "ENFORCE"}),
        },
    )


def test_target_forwards_baggage_and_has_five_tools():
    t = synth()
    tgt = next(iter(t.find_resources("AWS::BedrockAgentCore::GatewayTarget").values()))["Properties"]
    assert "baggage" in tgt["MetadataConfiguration"]["AllowedRequestHeaders"]
    tools = tgt["TargetConfiguration"]["Mcp"]["Lambda"]["ToolSchema"]["InlinePayload"]
    assert {x["Name"] for x in tools} == {
        "lookup_my_payments",
        "lookup_my_orders",
        "check_refund",
        "request_payout",
        "handoff_to_owner",
    }


def test_policies_cap_payouts_and_guard_handoff_summary():
    t = synth()
    stmts = [
        json.dumps(p["Properties"]["Definition"]["Policy"]["Statement"])  # Fn::Join with the gateway ARN
        for p in t.find_resources("AWS::BedrockAgentCore::Policy").values()
    ]
    assert any("yatiri___request_payout" in s and "amount_cents <= 5000" in s for s in stmts)
    assert any(
        "yatiri___handoff_to_owner" in s and "PromptAttack" in s and "lessThanOrEqual" in s for s in stmts
    )
    assert not any("request_payout" in s and "amount_cents" not in s for s in stmts)


def test_harness_role_can_invoke_hooks_and_gateway_only():
    t = synth()
    stmts = json.dumps(
        [
            s
            for p in t.find_resources("AWS::IAM::Policy").values()
            for s in p["Properties"]["PolicyDocument"]["Statement"]
        ]
    )
    assert "bedrock-agentcore:InvokeGateway" in stmts and "bedrock-agentcore:ListEvents" in stmts


def test_each_cedar_policy_has_exactly_one_statement():
    """CreatePolicy rejects a definition with more than one statement ("Expected exactly one policy statement")."""
    for p in synth().find_resources("AWS::BedrockAgentCore::Policy").values():
        stmt = json.dumps(p["Properties"]["Definition"]["Policy"]["Statement"])
        assert stmt.count("permit (") + stmt.count("forbid (") == 1, stmt


def test_policy_names_match_policies_module():
    from yatiri.policies import POLICIES

    names = {
        p["Properties"]["Name"] for p in synth().find_resources("AWS::BedrockAgentCore::Policy").values()
    }
    assert names == set(POLICIES)


def test_memory_has_no_cross_session_facts():  # what-broke #1: SEMANTIC facts were shared by every customer
    h = next(iter(synth().find_resources("AWS::BedrockAgentCore::Harness").values()))["Properties"]
    assert h["Memory"]["ManagedMemoryConfiguration"]["Strategies"] == ["SUMMARIZATION"]


def test_system_prompt_answers_in_customer_language():
    t = synth()
    h = next(iter(t.find_resources("AWS::BedrockAgentCore::Harness").values()))["Properties"]
    text = h["SystemPrompt"][0]["Text"].lower()
    assert "quechua" in text
    assert "resumen para la dueña" in text and "siempre en español" in text


def test_harness_model_is_a_deploy_setting():
    app = cdk.App()
    env = cdk.Environment(account="123456789012", region="us-east-1")
    data = DataStack(app, "YatiriData", env=env)
    compute = ComputeStack(
        app,
        "YatiriCompute",
        data=data,
        decider_url="https://d.example/",
        decider_arn="arn:aws:lambda:us-east-1:123456789012:function:decider",
        env=env,
    )
    t = Template.from_stack(
        AgentStack(app, "YatiriAgent", compute=compute, model_id="us.anthropic.claude-haiku-5-5", env=env)
    )
    h = next(iter(t.find_resources("AWS::BedrockAgentCore::Harness").values()))["Properties"]
    assert h["Model"]["BedrockModelConfig"]["ModelId"] == "us.anthropic.claude-haiku-5-5"
