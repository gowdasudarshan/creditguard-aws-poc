variable "aws_region" {
  description = "AWS region for the persistent Terraform state bucket"
  type        = string
  default     = "ap-south-1"
}

variable "github_repo" {
  description = "GitHub repository in owner/repo format (e.g., octocat/aws-poc)"
  type        = string
}

variable "create_oidc_provider" {
  description = "Set to false if token.actions.githubusercontent.com OIDC provider already exists in this AWS account"
  type        = bool
  default     = true
}

variable "alert_email" {
  description = "Email address for AWS Budget alerts (leave blank to skip)"
  type        = string
  default     = ""
}

variable "monthly_budget_usd" {
  description = "Monthly AWS cost threshold in USD before alerting"
  type        = number
  default     = 10
}
