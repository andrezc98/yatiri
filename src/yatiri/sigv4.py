"""POST JSON to an AWS_IAM Lambda Function URL, signed with SigV4 using the caller's credentials."""

import json
import urllib.request


def post_json(
    url: str,
    body: bytes,
    headers: dict,
    timeout: float = 10.0,
    service: str = "lambda",
    region: str | None = None,
) -> dict:
    import boto3
    from botocore.auth import SigV4Auth
    from botocore.awsrequest import AWSRequest

    session = boto3.Session()
    req = AWSRequest(
        method="POST", url=url, data=body, headers={"content-type": "application/json", **headers}
    )
    SigV4Auth(session.get_credentials(), service, region or session.region_name or "us-east-1").add_auth(req)
    http = urllib.request.Request(url, data=body, headers=dict(req.headers), method="POST")
    with urllib.request.urlopen(http, timeout=timeout) as r:
        return json.loads(r.read())
