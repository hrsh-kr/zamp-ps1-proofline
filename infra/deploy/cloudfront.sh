#!/usr/bin/env bash
# Put CloudFront in front of the EC2 origin and lock the origin to CloudFront.
#   - viewer: https://<id>.cloudfront.net (AWS-managed cert), HTTP→HTTPS redirect
#   - nothing cached (managed CachingDisabled); all viewer headers except Host forwarded
#     (so the basic-auth Authorization header reaches Caddy, and Caddy sees its own hostname)
#   - origin over HTTPS to the sslip hostname (Caddy's Let's Encrypt cert matches it)
#   - a secret X-Origin-Secret header from CloudFront that Caddy requires
#   - 443 on the security group restricted to CloudFront's origin-facing prefix list
# Needs infra/aws/cloudfront-policy.json attached to the deployer. Re-runnable.
#
# RECOVERY if 443 is ever closed by mistake (re-opens HTTPS to the world, as before):
#   aws ec2 authorize-security-group-ingress --group-name proofline-web --protocol tcp --port 443 --cidr 0.0.0.0/0
set -euo pipefail
P=(--profile "${AWS_PROFILE:-default}")
HERE="$(cd "$(dirname "$0")" && pwd)"
read -r _ IP < "$HERE/.instance"
ORIGIN="${IP//./-}.sslip.io"
CACHING_DISABLED=4135ea2d-6df8-44a3-9df3-4b5a84be39ad
ALL_VIEWER_EXCEPT_HOST=b689b0a8-53d0-40ab-baf2-68738e2966ac

# 1. The shared origin secret lives in .env.prod (Caddy reads it as ORIGIN_SECRET).
if ! grep -q '^ORIGIN_SECRET=' "$HERE/.env.prod"; then
  echo "ORIGIN_SECRET=$(openssl rand -hex 24)" >> "$HERE/.env.prod"
fi
SECRET=$(grep '^ORIGIN_SECRET=' "$HERE/.env.prod" | cut -d= -f2)

# 2. Distribution (found by its comment, created if missing).
DIST=$(aws cloudfront list-distributions "${P[@]}" --query "DistributionList.Items[?Comment=='proofline-demo'].Id | [0]" --output text 2>/dev/null || echo None)
if [ "$DIST" = "None" ] || [ -z "$DIST" ]; then
  CFG=$(mktemp)
  cat > "$CFG" <<JSON
{
  "CallerReference": "proofline-$(date +%s)",
  "Comment": "proofline-demo",
  "Enabled": true,
  "PriceClass": "PriceClass_200",
  "HttpVersion": "http2and3",
  "Origins": {"Quantity": 1, "Items": [{
    "Id": "ec2-origin",
    "DomainName": "$ORIGIN",
    "CustomHeaders": {"Quantity": 1, "Items": [{"HeaderName": "X-Origin-Secret", "HeaderValue": "$SECRET"}]},
    "CustomOriginConfig": {
      "HTTPPort": 80, "HTTPSPort": 443, "OriginProtocolPolicy": "https-only",
      "OriginSslProtocols": {"Quantity": 1, "Items": ["TLSv1.2"]},
      "OriginReadTimeout": 60, "OriginKeepaliveTimeout": 5
    }
  }]},
  "DefaultCacheBehavior": {
    "TargetOriginId": "ec2-origin",
    "ViewerProtocolPolicy": "redirect-to-https",
    "AllowedMethods": {"Quantity": 7, "Items": ["GET","HEAD","OPTIONS","PUT","POST","PATCH","DELETE"],
                       "CachedMethods": {"Quantity": 2, "Items": ["GET","HEAD"]}},
    "CachePolicyId": "$CACHING_DISABLED",
    "OriginRequestPolicyId": "$ALL_VIEWER_EXCEPT_HOST",
    "Compress": true
  }
}
JSON
  DIST=$(aws cloudfront create-distribution "${P[@]}" --distribution-config "file://$CFG" --query "Distribution.Id" --output text)
  rm -f "$CFG"
  echo "created distribution $DIST; waiting for it to deploy (5-15 min)…"
  aws cloudfront wait distribution-deployed "${P[@]}" --id "$DIST"
fi
DOMAIN=$(aws cloudfront get-distribution "${P[@]}" --id "$DIST" --query "Distribution.DomainName" --output text)
echo "$DIST $DOMAIN" > "$HERE/.cloudfront"

# 3. Caddy requires the secret (regenerate the server Caddyfile from the template, keep the login).
"$HERE/ship.sh"

# 4. Lock 443 to CloudFront, but only after proving the CloudFront path works end to end.
PL=$(aws ec2 describe-managed-prefix-lists "${P[@]}" --region us-east-1 \
  --filters Name=prefix-list-name,Values=com.amazonaws.global.cloudfront.origin-facing \
  --query "PrefixLists[0].PrefixListId" --output text)
SG=$(aws ec2 describe-security-groups "${P[@]}" --region us-east-1 --group-names proofline-web --query "SecurityGroups[0].GroupId" --output text)
[ -n "$PL" ] && [ "$PL" != "None" ] || { echo "CloudFront prefix list not found; leaving 443 open"; exit 1; }

if ! out=$(aws ec2 authorize-security-group-ingress "${P[@]}" --region us-east-1 --group-id "$SG" \
    --ip-permissions "IpProtocol=tcp,FromPort=443,ToPort=443,PrefixListIds=[{PrefixListId=$PL,Description=cloudfront}]" 2>&1); then
  echo "$out" | grep -q "InvalidPermission.Duplicate" || { echo "authorize failed, leaving 443 open: $out"; exit 1; }
fi
HAS=$(aws ec2 describe-security-groups "${P[@]}" --region us-east-1 --group-ids "$SG" \
  --query "SecurityGroups[0].IpPermissions[?FromPort==\`443\`].PrefixListIds[].PrefixListId" --output text)
echo "$HAS" | grep -q "$PL" || { echo "prefix-list rule not present, leaving 443 open"; exit 1; }

# The check runs FROM THE SERVER (clean network; the dev Mac's firewall re-signs TLS).
source "$HERE/.secrets"
CODE=$(ssh -i "$HOME/.ssh/proofline-key.pem" -o ConnectTimeout=15 "ec2-user@$IP" \
  "curl -s -o /dev/null -w '%{http_code}' -u '$user:$password' https://$DOMAIN/api/health" || echo 000)
if [ "$CODE" != "200" ]; then
  echo "CloudFront path not healthy (HTTP $CODE); leaving 443 open"
  exit 1
fi
aws ec2 revoke-security-group-ingress "${P[@]}" --region us-east-1 --group-id "$SG" --protocol tcp --port 443 --cidr 0.0.0.0/0 >/dev/null 2>&1 || true
echo "origin locked to CloudFront. demo URL: https://$DOMAIN"
