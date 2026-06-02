terraform {
  required_version = ">= 1.7"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.50"
    }
  }

  # Remote state — S3 + DynamoDB lock
  # Bucket and table must be created before first init (bootstrap/state.tf)
  backend "s3" {
    bucket         = "yug-terraform-state-ap-south-1"
    key            = "yug-v1/terraform.tfstate"
    region         = "ap-south-1"
    dynamodb_table = "yug-terraform-locks"
    encrypt        = true
  }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project     = "yug-v1"
      Environment = var.environment
      ManagedBy   = "terraform"
    }
  }
}

# Fetch current AWS account ID
data "aws_caller_identity" "current" {}
data "aws_availability_zones" "available" { state = "available" }
