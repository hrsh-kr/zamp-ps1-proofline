#!/usr/bin/env bash
# One-time: security group, key pair, Arm EC2 instance with the proofline-ec2 role, Elastic IP.
# Idempotent enough to re-run: existing resources (by name tag) are reused.
set -euo pipefail
P=(--profile "${AWS_PROFILE:-default}" --region "${AWS_REGION:-us-east-1}")
HERE="$(cd "$(dirname "$0")" && pwd)"
KEY="$HOME/.ssh/proofline-key.pem"
MYIP="$(curl -s https://checkip.amazonaws.com)/32"
VPC=$(aws ec2 describe-vpcs "${P[@]}" --filters Name=isDefault,Values=true --query "Vpcs[0].VpcId" --output text)

SG=$(aws ec2 describe-security-groups "${P[@]}" --filters Name=group-name,Values=proofline-web Name=vpc-id,Values="$VPC" --query "SecurityGroups[0].GroupId" --output text)
if [ "$SG" = "None" ]; then
  SG=$(aws ec2 create-security-group "${P[@]}" --group-name proofline-web --description "Proofline demo: HTTPS public, SSH from deployer" --vpc-id "$VPC" --query GroupId --output text)
  aws ec2 authorize-security-group-ingress "${P[@]}" --group-id "$SG" --ip-permissions \
    "IpProtocol=tcp,FromPort=80,ToPort=80,IpRanges=[{CidrIp=0.0.0.0/0}]" \
    "IpProtocol=tcp,FromPort=443,ToPort=443,IpRanges=[{CidrIp=0.0.0.0/0}]" \
    "IpProtocol=tcp,FromPort=22,ToPort=22,IpRanges=[{CidrIp=$MYIP,Description=deployer}]" >/dev/null
fi

if [ ! -f "$KEY" ]; then
  aws ec2 create-key-pair "${P[@]}" --key-name proofline-key --query KeyMaterial --output text > "$KEY"
  chmod 400 "$KEY"
fi

ID=$(aws ec2 describe-instances "${P[@]}" --filters Name=tag:Name,Values=proofline Name=instance-state-name,Values=pending,running,stopped --query "Reservations[0].Instances[0].InstanceId" --output text)
if [ "$ID" = "None" ]; then
  AMI=$(aws ec2 describe-images "${P[@]}" --owners amazon --filters "Name=name,Values=al2023-ami-2023*-kernel-6.*-arm64" --query "sort_by(Images,&CreationDate)[-1].ImageId" --output text)
  ID=$(aws ec2 run-instances "${P[@]}" --image-id "$AMI" --instance-type t4g.small --key-name proofline-key \
    --security-group-ids "$SG" --iam-instance-profile Name=proofline-ec2 \
    --block-device-mappings "DeviceName=/dev/xvda,Ebs={VolumeSize=20,VolumeType=gp3}" \
    --metadata-options "HttpTokens=required,HttpPutResponseHopLimit=2" \
    --user-data "file://$HERE/user-data.sh" \
    --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=proofline}]" \
    --query "Instances[0].InstanceId" --output text)
fi
aws ec2 wait instance-running "${P[@]}" --instance-ids "$ID"

ALLOC=$(aws ec2 describe-addresses "${P[@]}" --filters Name=tag:Name,Values=proofline --query "Addresses[0].AllocationId" --output text)
if [ "$ALLOC" = "None" ]; then
  ALLOC=$(aws ec2 allocate-address "${P[@]}" --domain vpc --tag-specifications "ResourceType=elastic-ip,Tags=[{Key=Name,Value=proofline}]" --query AllocationId --output text)
fi
aws ec2 associate-address "${P[@]}" --instance-id "$ID" --allocation-id "$ALLOC" >/dev/null
IP=$(aws ec2 describe-addresses "${P[@]}" --allocation-ids "$ALLOC" --query "Addresses[0].PublicIp" --output text)
echo "$ID $IP" > "$HERE/.instance"
echo "instance $ID at $IP → https://${IP//./-}.sslip.io"
