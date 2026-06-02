output "alb_dns_name" {
  description = "ALB DNS name — point api.yug.arthaura.in CNAME here"
  value       = aws_lb.api.dns_name
}

output "cloudfront_domain" {
  description = "CloudFront distribution domain — point yug.arthaura.in CNAME here"
  value       = aws_cloudfront_distribution.frontend.domain_name
}

output "ecr_api_url" {
  description = "ECR repository URL for yug-api Docker image"
  value       = aws_ecr_repository.api.repository_url
}

output "ecr_frontend_url" {
  description = "ECR repository URL for yug-frontend Docker image"
  value       = aws_ecr_repository.frontend.repository_url
}

output "redis_primary_endpoint" {
  description = "ElastiCache Redis primary endpoint"
  value       = aws_elasticache_replication_group.main.primary_endpoint_address
  sensitive   = true
}

output "rds_endpoint" {
  description = "RDS instance endpoint"
  value       = aws_db_instance.main.address
  sensitive   = true
}

output "msk_bootstrap_brokers" {
  description = "MSK plaintext bootstrap brokers"
  value       = aws_msk_cluster.main.bootstrap_brokers
  sensitive   = true
}

output "frontend_bucket" {
  description = "S3 bucket name for frontend assets"
  value       = aws_s3_bucket.frontend.bucket
}

output "cloudwatch_dashboard_url" {
  description = "CloudWatch ops dashboard URL"
  value       = "https://${var.aws_region}.console.aws.amazon.com/cloudwatch/home?region=${var.aws_region}#dashboards:name=${local.name}-ops"
}

output "sns_alerts_arn" {
  description = "SNS topic ARN for alarms — subscribe your oncall email here"
  value       = aws_sns_topic.alerts.arn
}
