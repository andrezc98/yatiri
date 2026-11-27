"""CDK app. Refuses to run with any profile other than the hackathon sandbox (fv-lab)."""

import os
import sys

import aws_cdk as cdk

from infra.stacks.agent_stack import MODEL_ID, AgentStack
from infra.stacks.compute_stack import ComputeStack
from infra.stacks.data_stack import DataStack

if os.environ.get("AWS_PROFILE") != "fv-lab" and os.environ.get("GITHUB_ACTIONS") != "true":
    sys.exit("Refusing to synth/deploy: export AWS_PROFILE=fv-lab first (sandbox account only).")

app = cdk.App()
env = cdk.Environment(account=os.environ.get("CDK_DEFAULT_ACCOUNT"), region="us-east-1")
decider_url = app.node.try_get_context("decider_url") or "https://decider.invalid/"
decider_arn = (
    app.node.try_get_context("decider_arn")  # Lambda function or SageMaker endpoint ARN
    or app.node.try_get_context("decider_fn_arn")
    or "arn:aws:lambda:us-east-1:000000000000:function:none"
)

data = DataStack(app, "YatiriData", env=env)
compute = ComputeStack(
    app, "YatiriCompute", data=data, decider_url=decider_url, decider_arn=decider_arn, env=env
)
AgentStack(
    app, "YatiriAgent", compute=compute, model_id=app.node.try_get_context("agent_model") or MODEL_ID, env=env
)
app.synth()
