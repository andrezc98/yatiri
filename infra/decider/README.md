# Strands Decider (self-hosted, Lambda CPU)

Source: `strands-labs/strands-decider` tag **v0.4.0**, kit `deploy/lambda` (TypeScript CDK, arm64 Lambda,
llama.cpp Q8_0, IAM-authenticated Function URL). Model: `strands-decider-2B-qwen3.5-v1-2610-q8_0`.

Contract (`src/strands_decider/schema.py`): `POST <FunctionUrl>v1/systemone`
`{"state": str|dict, "questions": {name: {type: noul|choice|score, instructions, criteria}}}` →
`{"model", "answers": {name: {"type":"noul","noul":p} | {"type":"choice","choice":k,"probabilities":{..},"confidence":c}}, "usage"}`.
Upstream measurement: 1.6–2.4 s for three questions on a short state.

Deploy (needs approval; AWS_PROFILE=fv-lab, ~10 min, image built in CodeBuild):
    git clone --branch v0.4.0 https://github.com/strands-labs/strands-decider.git && cd strands-decider/deploy/lambda
    npm install && AWS_PROFILE=fv-lab npx cdk deploy
Then pass its outputs to our stacks: `-c decider_url=<FunctionUrl> -c decider_fn_arn=<FunctionArn>`.
Upgrade path if latency hurts: the repo's `deploy/lambda-gpu` (Lambda Managed Instances, e.g. g4dn.xlarge).

## SageMaker GPU endpoint (2026-11-25)
Needs approval (deploy, e2e rerun and destroy are each a live run). Same kit repo, `deploy/sagemaker` (checkout v0.4.0-12-g6d85079): one `ml.g6.xlarge` real-time endpoint running the published
strands-decider DLC with full weights (no Q8_0), no cold start while it runs, billed per hour whether called or not.
    cd strands-decider/deploy/sagemaker && npm install
    AWS_PROFILE=fv-lab AWS_REGION=us-east-2 npx cdk deploy -c fallback_instance_types=ml.g5.xlarge,ml.g6e.xlarge
(us-east-1 had no g6 capacity on 2026-11-25; us-east-2 placed it on ml.g5.xlarge. See docs/measurements/decider-latency.md.)
YatiriCompute deploys need the CDK CLI that matches the app: `npx -y aws-cdk@2.1149.0 deploy YatiriCompute -e ...`.
Then: `-c decider_url=https://runtime.sagemaker.us-east-2.amazonaws.com/endpoints/strands-decider-2b-qwen3-5-v1-2610/invocations
-c decider_arn=arn:aws:sagemaker:us-east-2:<account>:endpoint/strands-decider-2b-qwen3-5-v1-2610`.
The client signs for `sagemaker` and posts to the URL as given; the hooks role gets `sagemaker:InvokeEndpoint`.
Turn off with `npx cdk destroy` and redeploy YatiriCompute with the Lambda URL/ARN (the Lambda stack stays as fallback).
Full weights vs Q8_0 can move scores slightly: rerun e2e (and check thresholds) after switching.
