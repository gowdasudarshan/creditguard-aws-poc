output "cluster_name" {
  value = aws_eks_cluster.this.name
}

output "cluster_endpoint" {
  value = aws_eks_cluster.this.endpoint
}

output "irsa_role_arn" {
  description = "IAM role annotated onto k8s ServiceAccount creditguard-sa"
  value       = aws_iam_role.creditguard_irsa.arn
}

output "kubeconfig_command" {
  value = "aws eks update-kubeconfig --region ${var.aws_region} --name ${aws_eks_cluster.this.name}"
}
