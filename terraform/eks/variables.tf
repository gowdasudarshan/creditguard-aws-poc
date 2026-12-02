variable "aws_region" {
  description = "AWS region for the ephemeral EKS cluster"
  type        = string
  default     = "ap-south-1"
}

variable "cluster_name" {
  description = "Name of the ephemeral EKS cluster"
  type        = string
  default     = "creditguard-ephemeral"
}

variable "eks_version" {
  description = "Kubernetes version in EKS Standard Support ($0.10/hr control plane)"
  type        = string
  default     = "1.35"
}

variable "spot_instance_types" {
  description = "Low-cost EC2 Spot instance types for EKS worker nodes"
  type        = list(string)
  default     = ["t3.small", "t3a.small"]
}

variable "desired_nodes" {
  description = "Desired number of Spot worker nodes"
  type        = number
  default     = 1
}
