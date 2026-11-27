import json

import aws_cdk as cdk
from aws_cdk.assertions import Match, Template

from infra.stacks.compute_stack import ComputeStack
from infra.stacks.data_stack import DataStack

DECIDER_ARN = "arn:aws:lambda:us-east-1:123456789012:function:decider"


def synth(decider_arn=DECIDER_ARN):
    app = cdk.App()
    env = cdk.Environment(account="123456789012", region="us-east-1")
    data = DataStack(app, "YatiriData", env=env)
    compute = ComputeStack(
        app,
        "YatiriCompute",
        data=data,
        decider_url="https://d.lambda-url.us-east-1.on.aws/",
        decider_arn=decider_arn,
        env=env,
    )
    return Template.from_stack(data), Template.from_stack(compute), compute


def _policies(t):
    return t.find_resources("AWS::IAM::Policy")


def _statements_for_role(t, role_logical_prefix):
    out = []
    for p in _policies(t).values():
        roles = json.dumps(p["Properties"].get("Roles", []))
        if role_logical_prefix in roles:
            out += p["Properties"]["PolicyDocument"]["Statement"]
    return out


def test_tables_exist():
    data, _, _ = synth()
    data.resource_count_is("AWS::DynamoDB::Table", 6)


def test_pagos_url_requires_iam():
    _, compute, _ = synth()
    compute.has_resource_properties("AWS::Lambda::Url", {"AuthType": "AWS_IAM"})


def test_tools_role_cannot_read_owner_secret():
    _, compute, _ = synth()
    stmts = json.dumps(_statements_for_role(compute, "ToolsFn"))
    assert "OwnerSecret" not in stmts
    assert "AgentSecret" in stmts


def test_tenant_role_pins_leading_keys_to_shop_tag():
    _, compute, _ = synth()
    stmts = json.dumps(
        [s for p in _policies(compute).values() for s in p["Properties"]["PolicyDocument"]["Statement"]]
    )
    assert "dynamodb:LeadingKeys" in stmts and "${aws:PrincipalTag/shop_id}" in stmts


def test_tools_role_has_no_direct_ledger_access():
    _, compute, _ = synth()
    stmts = _statements_for_role(compute, "ToolsFn")
    ledger_refs = [s for s in stmts if "LedgerTable" in json.dumps(s)]
    assert ledger_refs == []


def test_audit_table_cannot_be_rewritten():
    _, compute, _ = synth()
    stmts = [s for p in _policies(compute).values() for s in p["Properties"]["PolicyDocument"]["Statement"]]
    denies = [s for s in stmts if s.get("Effect") == "Deny" and "AuditTable" in json.dumps(s)]
    assert denies and {"dynamodb:UpdateItem", "dynamodb:DeleteItem"} <= set(denies[0]["Action"])


def test_hooks_can_invoke_decider_url():
    """Function URLs created since Oct 2025 need InvokeFunctionUrl AND InvokeFunction (live run denied without)."""
    _, compute, _ = synth()
    compute.has_resource_properties(
        "AWS::IAM::Policy",
        {
            "PolicyDocument": {
                "Statement": Match.array_with(
                    [
                        Match.object_like(
                            {
                                "Action": ["lambda:InvokeFunctionUrl", "lambda:InvokeFunction"],
                                "Resource": DECIDER_ARN,
                            }
                        )
                    ]
                )
            }
        },
    )


def test_decider_timeout_fits_inside_hook_timeout():
    """Live: the Decider takes 5–12 s warm on Graviton2; 8 s timed out and cascaded into cold starts."""
    _, compute, _ = synth()
    fns = compute.find_resources("AWS::Lambda::Function")
    hooks = next(
        f["Properties"] for f in fns.values() if f["Properties"].get("FunctionName") == "yatiri-hooks"
    )
    t = float(hooks["Environment"]["Variables"]["DECIDER_TIMEOUT_S"])
    assert 10 <= t <= hooks["Timeout"] - 2


def test_hooks_can_invoke_sagemaker_decider():
    arn = "arn:aws:sagemaker:us-east-1:123456789012:endpoint/strands-decider-2b-qwen3-5-v1-2610"
    _, compute, _ = synth(arn)
    compute.has_resource_properties(
        "AWS::IAM::Policy",
        {
            "PolicyDocument": {
                "Statement": Match.array_with(
                    [Match.object_like({"Action": "sagemaker:InvokeEndpoint", "Resource": arn})]
                )
            }
        },
    )
