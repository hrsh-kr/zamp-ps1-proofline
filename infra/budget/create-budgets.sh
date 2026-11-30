#!/usr/bin/env bash
# Creates two AWS Budgets with email alerts for this project.
#   1. proofline-monthly-total  $25/month, all services: alert at 50% and 80% actual, 100% forecast
#   2. proofline-ai-services    $15/month, Bedrock + Textract only: alert at 80% and 100% actual
#
# Usage:  infra/budget/create-budgets.sh you@example.com [aws-profile]
# Needs:  budgets:ViewBudget and budgets:ModifyBudget (see README "Budget alerts").
# Safe to re-run: existing budgets with these names are left as they are.
set -euo pipefail

EMAIL="${1:?usage: $0 email [aws-profile]}"
PROFILE="${2:-default}"
AWS=(aws --profile "$PROFILE" --region us-east-1)
ACCOUNT="$("${AWS[@]}" sts get-caller-identity --query Account --output text)"

exists() {
  "${AWS[@]}" budgets describe-budget --account-id "$ACCOUNT" --budget-name "$1" >/dev/null 2>&1
}

notification() { # type threshold
  printf '{"Notification":{"NotificationType":"%s","ComparisonOperator":"GREATER_THAN","Threshold":%s,"ThresholdType":"PERCENTAGE"},"Subscribers":[{"SubscriptionType":"EMAIL","Address":"%s"}]}' \
    "$1" "$2" "$EMAIL"
}

create() { # name amount cost-filters-json notifications-json
  local name="$1" amount="$2" filters="$3" notes="$4"
  if exists "$name"; then
    echo "• $name already exists, leaving it unchanged"
    return
  fi
  "${AWS[@]}" budgets create-budget --account-id "$ACCOUNT" \
    --budget "{\"BudgetName\":\"$name\",\"BudgetType\":\"COST\",\"TimeUnit\":\"MONTHLY\",\"BudgetLimit\":{\"Amount\":\"$amount\",\"Unit\":\"USD\"},\"CostFilters\":$filters}" \
    --notifications-with-subscribers "$notes"
  echo "✓ $name (\$$amount/month) created; alerts go to $EMAIL"
}

create "proofline-monthly-total" "25" "{}" \
  "[$(notification ACTUAL 50),$(notification ACTUAL 80),$(notification FORECASTED 100)]"

create "proofline-ai-services" "15" '{"Service":["Amazon Bedrock","Amazon Textract"]}' \
  "[$(notification ACTUAL 80),$(notification ACTUAL 100)]"

echo "AWS sends a confirmation only when an alert fires; budgets are visible in Billing → Budgets."
