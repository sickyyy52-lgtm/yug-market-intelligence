variable "aws_region" {
  description = "AWS region for all resources"
  type        = string
  default     = "ap-south-1"
}

variable "environment" {
  description = "Deployment environment"
  type        = string
  default     = "production"
  validation {
    condition     = contains(["production", "staging"], var.environment)
    error_message = "environment must be 'production' or 'staging'."
  }
}

variable "app_name" {
  description = "Application name prefix for resource naming"
  type        = string
  default     = "yug"
}

# ── Network ───────────────────────────────────────────────────────────────────
variable "vpc_cidr" {
  description = "CIDR block for the VPC"
  type        = string
  default     = "10.0.0.0/16"
}

variable "public_subnet_cidrs" {
  description = "CIDR blocks for public subnets (2 AZs)"
  type        = list(string)
  default     = ["10.0.0.0/24", "10.0.1.0/24"]
}

variable "private_subnet_cidrs" {
  description = "CIDR blocks for private subnets (2 AZs)"
  type        = list(string)
  default     = ["10.0.10.0/24", "10.0.11.0/24"]
}

# ── ECS ───────────────────────────────────────────────────────────────────────
variable "api_image_tag" {
  description = "Docker image tag to deploy for yug-api"
  type        = string
  default     = "latest"
}

variable "api_cpu" {
  description = "ECS task CPU units (256 = 0.25 vCPU)"
  type        = number
  default     = 512
}

variable "api_memory" {
  description = "ECS task memory (MiB)"
  type        = number
  default     = 1024
}

variable "api_desired_count" {
  description = "Number of ECS tasks to run"
  type        = number
  default     = 2
}

# ── Database ──────────────────────────────────────────────────────────────────
variable "db_instance_class" {
  description = "RDS instance class"
  type        = string
  default     = "db.t4g.medium"
}

variable "db_allocated_storage" {
  description = "RDS allocated storage (GiB)"
  type        = number
  default     = 50
}

variable "db_name" {
  description = "PostgreSQL database name"
  type        = string
  default     = "igrix"
}

# ── Redis ─────────────────────────────────────────────────────────────────────
variable "redis_node_type" {
  description = "ElastiCache node type"
  type        = string
  default     = "cache.t4g.small"
}

# ── Domain ────────────────────────────────────────────────────────────────────
variable "domain_name" {
  description = "Primary domain for CloudFront/ALB (e.g. yug.arthaura.in)"
  type        = string
  default     = "yug.arthaura.in"
}

variable "api_domain_name" {
  description = "API subdomain (e.g. api.yug.arthaura.in)"
  type        = string
  default     = "api.yug.arthaura.in"
}

variable "acm_certificate_arn" {
  description = "ACM certificate ARN for HTTPS (must be in us-east-1 for CloudFront)"
  type        = string
  default     = ""
}

variable "acm_certificate_arn_regional" {
  description = "ACM certificate ARN for ALB (ap-south-1)"
  type        = string
  default     = ""
}
