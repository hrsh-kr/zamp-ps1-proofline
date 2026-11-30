#!/usr/bin/env bash
# Point the SSH rule at this machine's current public IP (dynamic IPs change). Only one address
# is ever allowed: the old rule is revoked before the new one is added.
set -euo pipefail
P=(--profile "${AWS_PROFILE:-default}" --region "${AWS_REGION:-us-east-1}")
SG=$(aws ec2 describe-security-groups "${P[@]}" --group-names proofline-web --query "SecurityGroups[0].GroupId" --output text)
NOW="$(curl -s https://checkip.amazonaws.com)/32"
for OLD in $(aws ec2 describe-security-groups "${P[@]}" --group-ids "$SG" --query "SecurityGroups[0].IpPermissions[?FromPort==\`22\`].IpRanges[].CidrIp" --output text); do
  [ "$OLD" = "$NOW" ] && { echo "SSH already allowed from this IP"; exit 0; }
  aws ec2 revoke-security-group-ingress "${P[@]}" --group-id "$SG" --protocol tcp --port 22 --cidr "$OLD" >/dev/null
done
aws ec2 authorize-security-group-ingress "${P[@]}" --group-id "$SG" --ip-permissions "IpProtocol=tcp,FromPort=22,ToPort=22,IpRanges=[{CidrIp=$NOW,Description=deployer}]" >/dev/null
echo "SSH now allowed only from this machine's current IP"
